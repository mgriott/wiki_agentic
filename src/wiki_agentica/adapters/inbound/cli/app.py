"""CLI ``wiki`` (typer). Recibe sus dependencias ya construidas desde ``bootstrap``."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import typer
import yaml

from wiki_agentica.adapters.inbound.mcp.server import build_mcp_server
from wiki_agentica.application.chat.query import SearchFilters
from wiki_agentica.application.diagnostics import CheckResult, CheckStatus, overall_status
from wiki_agentica.application.ingestion.runner import RunOutcome
from wiki_agentica.application.services import WikiApp
from wiki_agentica.application.use_cases.batch import expand_inputs, file_sha256
from wiki_agentica.application.use_cases.summaries import SummaryError
from wiki_agentica.domain.errors import DomainError
from wiki_agentica.domain.models import JobEvent, Locator
from wiki_agentica.domain.states import JobState, LocatorKind, ReviewDecision

_ICONS = {CheckStatus.OK: "✅", CheckStatus.WARN: "⚠️ ", CheckStatus.ERROR: "❌"}
_STATE_ICONS = {
    JobState.PUBLISHED: "✅",
    JobState.NEEDS_REVIEW: "⏸️ ",
    JobState.DUPLICATE: "♻️ ",
    JobState.REJECTED: "⛔",
    JobState.FAILED: "❌",
    JobState.QUARANTINED: "🔒",
}

_BAD_STATES = (JobState.FAILED, JobState.REJECTED, JobState.QUARANTINED)

AppFactory = Callable[[], AbstractAsyncContextManager[WikiApp]]
ListenerRegistrar = Callable[[Callable[[JobEvent], None]], None]

WorkspaceOpt = Annotated[str, typer.Option("--workspace", "-w", help="Workspace de trabajo.")]


def format_locator(locator: Locator) -> str:
    match locator.kind:
        case LocatorKind.PAGES:
            return "pág. " + ", ".join(map(str, locator.pages))
        case LocatorKind.SHEETS:
            return "hoja " + ", ".join(locator.sheets)
        case LocatorKind.SLIDES:
            return "diap. " + ", ".join(map(str, locator.slides))
        case LocatorKind.SECTION:
            return "sección"


def _locator_text(locator: dict[str, Any]) -> str:
    kind = locator.get("kind")
    if kind == "pages":
        return "pág. " + ", ".join(map(str, locator.get("pages", [])))
    if kind == "sheets":
        return "hoja " + ", ".join(locator.get("sheets", []))
    if kind == "slides":
        return "diap. " + ", ".join(map(str, locator.get("slides", [])))
    return "sección"


def _write_run(out: Path, config: Any, summary: Any, items: Any) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for filename, payload in (
        ("config.json", config),
        ("summary.json", summary),
        ("items.json", items),
    ):
        (out / filename).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
        )


_OUTCOME_ICONS = {"ok": "✅", "partial": "⚠️ ", "fail": "❌"}


async def _eval_answers(
    wiki: WikiApp,
    raw: list[dict[str, Any]],
    dataset_info: dict[str, Any],
    runs_dir: Path,
    name: str,
    only: set[str] | None,
    judge: bool,
) -> Path:
    if not wiki.llm_configured:
        raise typer.BadParameter("--answers necesita un LLM configurado (WIKI_LLM_PROVIDER)")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    report = await wiki.evaluate_answers(
        dataset_info["workspace"], raw, only=only, judge=judge, thread_prefix=f"EVAL-{stamp}"
    )
    typer.echo(
        f"{'id':<5} {'res':<3} {'fallo':<10} {'gold R/E/O/C':<13} {'cob.':>5} {'herr.':>5} {'s':>6}"
    )
    for i in report.items:
        flags = "".join(
            "x" if group else "·"
            for group in (i.retrieved_gold, i.delivered_gold, i.omitted_gold, i.cited_gold)
        )
        coverage = f"{i.coverage:.2f}" if i.coverage is not None else "—"
        typer.echo(
            f"{i.id:<5} {_OUTCOME_ICONS[i.outcome]:<3} {i.failure or '':<10} {flags:<13} "
            f"{coverage:>5} {len(i.tool_calls):>5} {i.seconds:>6.1f}"
        )
    summary = report.summary()
    typer.echo("")
    for key, value in summary.items():
        typer.echo(f"{key:<26} {value}")
    out = runs_dir / f"{stamp}-{name}"
    config = {
        "kind": "answers",
        **dataset_info,
        "judge": judge and wiki.judge_model is not None,
        "chat": wiki.chat_config,
        "retrieval": wiki.retrieval_config,
    }
    _write_run(out, config, summary, [asdict(i) for i in report.items])
    return out


_STATUS_ICONS = {
    "ok": "✓",
    "functional_error": "⚠",
    "infra_error": "✗",
    "timeout": "⏱",
    "cancelled": "⊘",
}


def _short(chunk_id: str) -> str:
    return chunk_id.split("#")[-1] if "#" in chunk_id else chunk_id


def _trace_detail(e: dict[str, Any]) -> str:
    kind = e["event"]
    if kind == "graph.node":
        return f"{e.get('graph')}.{e.get('node')}" + (" (pausa)" if e.get("interrupted") else "")
    if kind == "graph.run":
        return f"{e.get('graph')} {e.get('outcome', '')}".strip()
    if kind == "tool.call":
        return f"{e.get('tool')} → {e.get('evidence_count', 0)} evidencias"
    if kind == "retrieval.search":
        top = ", ".join(
            f"{_short(r['chunk_id'])}:{r['score']:.1f}" for r in e.get("results", [])[:5]
        )
        return f"{e.get('query_ref')} {e.get('params', {})} → {e.get('returned')} [{top}]"
    if kind == "retrieval.read":
        return f"{e.get('tool')} {len(e.get('chunk_ids', []))} fragmentos, {e.get('chars')} car."
    if kind == "context.assemble":
        window = f"/{e['context_window']}" if e.get("context_window") else ""
        return f"{e.get('messages')} mensajes, ≈{e.get('est_tokens')}{window} tokens"
    if kind == "context.truncate":
        dropped = ", ".join(_short(c) for c in e.get("dropped_chunk_ids", [])[:6])
        return f"✂️ {e.get('cause')}: {e.get('before_chars')} → {e.get('after_chars')} [{dropped}]"
    if kind == "llm.call":
        tools = ",".join(e.get("tool_calls") or []) or "texto"
        tokens = f"{e.get('input_tokens') or '?'}→{e.get('output_tokens') or '?'} tok"
        return f"{e.get('model')} #{e.get('attempt')} {tokens} · {tools}"
    if kind == "citation.verify":
        return f"{e.get('cited')} citas, sin respaldo: {e.get('unsupported') or '—'}"
    if kind == "chat.answer":
        c = e.get("chunks", {})
        parts = (
            f"recuperados {len(c.get('retrieved', []))} · entregados {len(c.get('delivered', []))}"
            f" · recortados {len(c.get('truncated', []))} · citados {len(c.get('cited', []))}"
        )
        flags = [
            k for k in ("evidence_insufficient", "llm_fallback", "budget_exhausted") if e.get(k)
        ]
        return parts + (f" · {', '.join(flags)}" if flags else "")
    if kind == "http.request":
        return f"{e.get('method')} {e.get('route')} → {e.get('status_code')}"
    if kind in ("docling.convert", "native.convert"):
        return f"{e.get('endpoint', '')} {e.get('docling_status', e.get('error_code', ''))}"
    if kind == "index.publish":
        return f"{e.get('doc_id')} v{e.get('version')} ({e.get('chunks')} fragmentos)"
    return ""


def _clip(text: str, full: bool, limit: int = 1200) -> str:
    if full or len(text) <= limit:
        return text
    return f"{text[:limit]}\n… [+{len(text) - limit} caracteres; usa --full]"


def _print_debug(event: dict[str, Any], full: bool) -> None:
    """Salida de ``ask --debug``: lo que entra y sale del LLM y de cada herramienta."""
    kind = event.get("type")
    if kind == "debug_run_config":
        config = {k: v for k, v in event.items() if k != "type"}
        typer.echo("⚙️  " + " · ".join(f"{k}={v}" for k, v in config.items()))
    elif kind == "debug_llm_input":
        messages = event["messages"]
        window = event.get("context_window")
        typer.echo("═" * 72)
        typer.echo(
            f"▶ ENTRADA AL LLM: {len(messages)} mensajes, {event['chars']} caracteres "
            f"(≈{event['est_tokens']} tokens{f' de {window}' if window else ''})"
        )
        if window and event["est_tokens"] > window:
            typer.echo("   ⚠️  EXCEDE LA VENTANA DEL MODELO: el proveedor recortará el prompt")
        for i, message in enumerate(messages):
            label = message["role"] + (f":{message['name']}" if message.get("name") else "")
            typer.echo(f"── [{i}] {label}")
            if message["content"]:
                typer.echo(_clip(message["content"], full))
            for call in message.get("tool_calls", []):
                typer.echo(f"   → {call['name']}({call['args']})")
    elif kind == "debug_llm_output":
        message = event["message"]
        typer.echo("◀ SALIDA DEL LLM")
        if message["content"]:
            typer.echo(_clip(message["content"], full))
        for call in message.get("tool_calls", []):
            typer.echo(f"   → {call['name']}({call['args']})")
    elif kind == "debug_tool_result":
        cut = event["raw_chars"] != event["sent_chars"]
        typer.echo("─" * 72)
        typer.echo(
            f"🔧 {event['name']}({event['args']}): {event['raw_chars']} → {event['sent_chars']} "
            f"caracteres{'  ✂️ RECORTADO' if cut else ''}"
        )
        if event["dropped_chunk_ids"]:
            typer.echo(f"   fragmentos que el LLM NO vio: {', '.join(event['dropped_chunk_ids'])}")
        typer.echo(_clip(event["content"], full))
    elif kind == "retry":
        typer.echo(f"↻ reintento: {event.get('reason')}")


def _print_event(event: JobEvent) -> None:
    typer.echo(f"  {event.ts:%H:%M:%S}  {event.state.value:<12} {event.message}")


def _print_outcome(outcome: RunOutcome) -> None:
    icon = _STATE_ICONS.get(outcome.state, "•")
    typer.echo(f"\n{icon} {outcome.job_id}: {outcome.state.value}")
    if outcome.error and outcome.state is not JobState.PUBLISHED:
        typer.echo(f"   {outcome.error}")
    if outcome.state is JobState.NEEDS_REVIEW:
        typer.echo(f"   Revisar con: wiki review {outcome.job_id} --approve|--reject --reviewer X")


async def _eval_delivery(
    wiki: WikiApp,
    raw: list[dict[str, Any]],
    dataset_info: dict[str, Any],
    runs_dir: Path,
    name: str,
) -> Path:
    report = wiki.evaluate_delivery(dataset_info["workspace"], raw)
    summary = report.summary()
    typer.echo(f"{'id':<6} {'tipo':<15} {'llega':>5}  cobert.  resumen")
    for item in report.items:
        mark = "sí" if item.gold_delivered else "no"
        target = {True: "✓", False: "✗", None: ""}[item.summary_on_target]
        flag = "  ⚠️ cita no encontrada" if item.unresolved_quotes else ""
        typer.echo(
            f"{item.id:<6} {item.type:<15} {mark:>5}  {item.coverage:6.2f}   "
            f"{item.summary_doc or '—'} {target}{flag}"
        )
    typer.echo("")
    for key, value in summary.items():
        typer.echo(f"{key:<24} {value}")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = runs_dir / f"{stamp}-{name}"
    out.mkdir(parents=True, exist_ok=True)
    config = {
        "kind": "delivery",
        **dataset_info,
        "search_k": report.search_k,
        "reads": report.reads,
        "retrieval": wiki.retrieval_config,
        "chat": wiki.chat_config,
    }
    _write_run(out, config, summary, [asdict(i) for i in report.items])
    return out


def build_cli(
    run_doctor: Callable[[], list[CheckResult]],
    app_factory: AppFactory,
    add_listener: ListenerRegistrar,
    default_workspace: str,
) -> typer.Typer:
    app = typer.Typer(
        name="wiki",
        help="Wiki Agéntica: ingesta gobernada y chat con citas verificables.",
        no_args_is_help=True,
    )

    def run(coro_factory: Callable[[WikiApp], Any]) -> Any:
        async def main() -> Any:
            async with app_factory() as wiki:
                return await coro_factory(wiki)

        try:
            return asyncio.run(main())
        except DomainError as exc:
            typer.echo(f"Error: {exc}", err=True)
            raise typer.Exit(code=2) from exc

    @app.callback()
    def _root() -> None:
        """Comandos de operación de la wiki."""

    @app.command()
    def doctor() -> None:
        """Verifica el entorno real: FTS5, poppler, Docling Serve, LLM y directorio de datos."""
        results = run_doctor()
        width = max(len(r.name) for r in results)
        for result in results:
            typer.echo(f"{_ICONS[result.status]} {result.name.ljust(width)}  {result.detail}")
        status = overall_status(results)
        typer.echo(f"\nEstado general: {status.value}")
        if status is CheckStatus.ERROR:
            raise typer.Exit(code=1)

    @app.command()
    def ingest(
        files: Annotated[
            list[Path],
            typer.Argument(exists=True, readable=True, help="Archivos o carpetas."),
        ],
        recursive: Annotated[
            bool, typer.Option("--recursive", "-r", help="Recorrer subcarpetas.")
        ] = False,
        include: Annotated[
            list[str] | None,
            typer.Option("--include", help="Solo estos patrones (p. ej. '*.pdf'); repetible."),
        ] = None,
        exclude: Annotated[
            list[str] | None, typer.Option("--exclude", help="Descartar patrones; repetible.")
        ] = None,
        fail_fast: Annotated[
            bool, typer.Option("--fail-fast", help="Detenerse en el primer archivo con error.")
        ] = False,
        retry_quarantined: Annotated[
            bool,
            typer.Option(
                "--retry-quarantined", help="Volver a procesar originales que están en cuarentena."
            ),
        ] = False,
        expect_sha256: Annotated[
            str | None, typer.Option(help="Hash SHA-256 esperado del original (solo 1 archivo).")
        ] = None,
        replaces: Annotated[
            str | None, typer.Option(help="Publicar como nueva versión de este DOC-xxxxxx.")
        ] = None,
        classification: Annotated[
            str | None,
            typer.Option(
                help="public | internal | confidential | restricted (por defecto: la configurada "
                "o, con --replaces, la de la versión previa)."
            ),
        ] = None,
        workspace: WorkspaceOpt = default_workspace,
    ) -> None:
        """Ingiere archivos o carpetas, uno a uno (cola secuencial).

        Antes de copiar cada archivo se calcula su SHA-256: si ya está publicado, en curso o en
        cuarentena se omite sin convertirlo otra vez.
        """
        paths = expand_inputs(
            files, recursive=recursive, include=include or (), exclude=exclude or ()
        )
        if not paths:
            raise typer.BadParameter("no hay archivos que ingerir (revise --include/--exclude)")
        if len(paths) > 1 and (expect_sha256 or replaces):
            raise typer.BadParameter("--expect-sha256 y --replaces solo admiten un archivo")
        add_listener(_print_event)

        async def go(wiki: WikiApp) -> dict[str, int]:
            counts: dict[str, int] = {}

            def tally(key: str) -> None:
                counts[key] = counts.get(key, 0) + 1

            for number, path in enumerate(paths, start=1):
                prefix = f"[{number}/{len(paths)}] " if len(paths) > 1 else ""
                typer.echo(f"\n📄 {prefix}{path.name}")
                if not replaces:
                    known = wiki.known_source(workspace, file_sha256(path))
                    if known is not None and not (
                        known.status == "quarantined" and retry_quarantined
                    ):
                        where = known.doc_id or known.job_id or "—"
                        label = {
                            "published": "sin cambios",
                            "in_progress": "en curso o en revisión",
                            "quarantined": "en cuarentena (use --retry-quarantined)",
                        }[known.status]
                        typer.echo(f"   ♻️  {label}: {where}")
                        tally("omitidos")
                        continue
                try:
                    job = await wiki.submit(
                        workspace,
                        path.name,
                        path.read_bytes(),
                        expect_sha256=expect_sha256,
                        replaces_doc_id=replaces,
                        classification=classification,
                    )
                except DomainError as exc:  # formato o tamaño no admitidos: sin trabajo
                    if len(paths) == 1:
                        raise  # un solo archivo: código 2, igual que HTTP 415
                    typer.echo(f"   ⛔ {exc}")
                    tally(JobState.REJECTED.value)
                    if fail_fast:
                        break
                    continue
                outcome = await wiki.run_job(job.job_id)
                _print_outcome(outcome)
                tally(outcome.state.value)
                if fail_fast and outcome.state in _BAD_STATES:
                    break
            return counts

        counts: dict[str, int] = run(go)
        if len(paths) > 1:
            summary = " · ".join(f"{k}: {v}" for k, v in sorted(counts.items()))
            typer.echo(f"\nResumen ({len(paths)} archivos): {summary}")
        if any(counts.get(s.value) for s in _BAD_STATES):
            raise typer.Exit(code=1)

    @app.command()
    def jobs(workspace: WorkspaceOpt = default_workspace, limit: int = 20) -> None:
        """Trabajos de ingesta recientes."""

        async def go(wiki: WikiApp) -> None:
            for job in wiki.jobs(workspace, limit):
                icon = _STATE_ICONS.get(job.state, "•")
                doc = job.doc_id or "—"
                typer.echo(
                    f"{icon} {job.job_id}  {job.state.value:<12} {doc:<11} "
                    f"{job.updated_at:%Y-%m-%d %H:%M}  {job.original_name}"
                )

        run(go)

    @app.command()
    def job(job_id: str) -> None:
        """Detalle y eventos de un trabajo."""

        async def go(wiki: WikiApp) -> None:
            info = wiki.job(job_id)
            typer.echo(
                f"{info.job_id}  {info.state.value}  {info.doc_id or '—'}  {info.original_name}"
            )
            if info.error:
                typer.echo(f"Error: {info.error}")
            for event in wiki.events(job_id):
                _print_event(event)

        run(go)

    @app.command()
    def review(
        job_id: str,
        approve: Annotated[bool, typer.Option("--approve/--reject", help="Decisión.")],
        reviewer: Annotated[str, typer.Option(help="Quién revisa.")],
        notes: str = "",
    ) -> None:
        """Aprueba o rechaza un documento en NEEDS_REVIEW (reanuda el grafo)."""
        add_listener(_print_event)
        decision = ReviewDecision.APPROVE if approve else ReviewDecision.REJECT
        outcome: RunOutcome = run(lambda wiki: wiki.review(job_id, decision, reviewer, notes))
        _print_outcome(outcome)

    @app.command()
    def retry(job_id: str) -> None:
        """Reintenta un trabajo FAILED."""
        add_listener(_print_event)
        outcome: RunOutcome = run(lambda wiki: wiki.retry(job_id))
        _print_outcome(outcome)

    @app.command()
    def search(
        query: str,
        k: Annotated[int, typer.Option("-k", help="Resultados.")] = 8,
        mode: Annotated[str, typer.Option(help="or | and")] = "or",
        fmt: Annotated[
            list[str] | None,
            typer.Option("--format", help="Solo este formato de origen (pdf, md…); repetible."),
        ] = None,
        classification: Annotated[
            list[str] | None,
            typer.Option(help="Solo esta clasificación (public, internal…); repetible."),
        ] = None,
        since: Annotated[
            str | None, typer.Option(help="Publicados desde esta fecha (AAAA-MM-DD).")
        ] = None,
        until: Annotated[
            str | None, typer.Option(help="Publicados antes de esta fecha (AAAA-MM-DD).")
        ] = None,
        summaries: Annotated[
            bool, typer.Option("--summaries", help="Mostrar también el resumen generado más afín.")
        ] = False,
        workspace: WorkspaceOpt = default_workspace,
    ) -> None:
        """Búsqueda BM25 directa con procedencia (depuración y evaluación)."""
        if mode not in ("or", "and"):
            raise typer.BadParameter("mode debe ser 'or' o 'and'")
        try:
            filters = SearchFilters.parse(fmt, classification, since, until)
        except ValueError as exc:
            raise typer.BadParameter(str(exc)) from exc

        async def go(wiki: WikiApp) -> None:
            hits = wiki.search(workspace, query, k, mode, filters)  # type: ignore[arg-type]
            if wiki.retrieval_config.get("rerank", "none") != "none":
                typer.echo(f"(rerank: {wiki.retrieval_config.get('rerank_model')})")
            if summaries and wiki.query is not None:
                for item in wiki.query.search_summaries(workspace, query, top_k=1):
                    typer.echo(f"📝 RESUMEN GENERADO ({item['level']}) · {item['title']}")
                    typer.echo(f"   {item['summary']}\n")
            if not hits:
                typer.echo("Sin resultados.")
            for rank, hit in enumerate(hits, 1):
                heading = " > ".join(hit.heading_path) or "—"
                flag = "" if hit.verification.value == "verified" else "  ⚠️ sin verificar"
                origin = f" · {hit.original_name}" if hit.original_name else ""
                typer.echo(f"{rank}. [{hit.chunk_id}] {hit.score:.3f}  {hit.title}{flag}")
                typer.echo(f"   {heading} · {format_locator(hit.locator)}{origin}")
                typer.echo(f"   {hit.snippet}")

        run(go)

    @app.command("eval")
    def eval_search(
        dataset: Annotated[
            Path, typer.Argument(exists=True, dir_okay=False, help="Dataset YAML.")
        ] = Path("eval/datasets/base-v1.yaml"),
        answers: Annotated[
            bool, typer.Option("--answers", help="Evaluar respuestas del chat (usa el LLM).")
        ] = False,
        delivery: Annotated[
            bool,
            typer.Option(
                "--delivery",
                help="Evidencia que entrega la búsqueda previa del chat (ADR-030; sin LLM).",
            ),
        ] = False,
        judge: Annotated[
            bool, typer.Option(help="Con --answers: cobertura de answer_points con un LLM juez.")
        ] = True,
        only: Annotated[
            str | None, typer.Option(help="Con --answers: ids separados por coma (q01,q05).")
        ] = None,
        k: Annotated[int, typer.Option("-k", help="Profundidad para Precision/nDCG.")] = 8,
        mode: Annotated[str, typer.Option(help="or | and")] = "or",
        name: Annotated[str | None, typer.Option(help="Nombre de la corrida.")] = None,
        runs_dir: Annotated[Path, typer.Option(help="Dónde guardar la corrida.")] = Path(
            "eval/runs"
        ),
        workspace: WorkspaceOpt = default_workspace,
    ) -> None:
        """Evalúa la búsqueda BM25 aislada (Recall@K, MRR, nDCG…) o, con --answers, el chat."""
        if mode not in ("or", "and"):
            raise typer.BadParameter("mode debe ser 'or' o 'and'")
        raw = yaml.safe_load(dataset.read_bytes()) or []
        dataset_info = {
            "dataset": str(dataset),
            "dataset_sha256": hashlib.sha256(dataset.read_bytes()).hexdigest(),
            "workspace": workspace,
        }
        if answers:
            ids = {i.strip() for i in only.split(",") if i.strip()} if only else None
            out = run(
                lambda wiki: _eval_answers(
                    wiki, raw, dataset_info, runs_dir, name or "answers", ids, judge
                )
            )
            typer.echo(f"\n(corrida guardada en {out})")
            return
        if delivery:
            out = run(
                lambda wiki: _eval_delivery(wiki, raw, dataset_info, runs_dir, name or "delivery")
            )
            typer.echo(f"\n(corrida guardada en {out})")
            return
        name = name or "search"

        async def go(wiki: WikiApp) -> Path:
            report = wiki.evaluate_search(workspace, raw, k, mode)  # type: ignore[arg-type]
            summary = report.summary()
            typer.echo(f"{'id':<6} {'tipo':<14} {'rango':>5}  R@1  R@5  R@{k:<3} RR    nDCG")
            for item in report.items:
                rank = str(item.first_rank) if item.first_rank else "—"
                flag = "  ⚠️ cita no encontrada en el corpus" if item.unresolved_quotes else ""
                typer.echo(
                    f"{item.id:<6} {item.type:<14} {rank:>5}  {item.recall[1]:.2f} "
                    f"{item.recall[5]:.2f} {item.recall.get(k, 0):.2f}  "
                    f"{item.rr:.2f}  {item.ndcg:.2f}{flag}"
                )
            typer.echo("")
            for key, value in summary.items():
                typer.echo(f"{key:<22} {value}")
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            out = runs_dir / f"{stamp}-{name}"
            out.mkdir(parents=True, exist_ok=True)
            config = {
                "kind": "search",
                **dataset_info,
                "k": k,
                "mode": mode,
                "query": "pregunta literal",
                "retrieval": wiki.retrieval_config,
                "documents": {
                    d.doc_id: {"version": d.version, "chunks": d.chunk_count}
                    for d in wiki.deps.index.list_documents(workspace)
                },
            }
            items = [
                {**asdict(i), "recall": {str(n): v for n, v in i.recall.items()}}
                for i in report.items
            ]
            _write_run(out, config, summary, items)
            return out

        out = run(go)
        typer.echo(f"\n(corrida guardada en {out})")

    @app.command()
    def ask(
        question: str,
        thread: Annotated[str | None, typer.Option(help="Continuar una conversación.")] = None,
        show_trace: Annotated[bool, typer.Option("--trace", help="Mostrar herramientas.")] = False,
        debug: Annotated[
            bool,
            typer.Option(
                "--debug", help="Mostrar el contexto exacto que recibe el LLM en cada llamada."
            ),
        ] = False,
        full: Annotated[
            bool, typer.Option("--full", help="Con --debug: no abreviar textos largos.")
        ] = False,
        workspace: WorkspaceOpt = default_workspace,
    ) -> None:
        """Pregunta al chat agéntico; responde con citas verificadas."""

        async def go(wiki: WikiApp) -> dict[str, Any]:
            if not wiki.llm_configured:
                typer.echo("(sin LLM configurado: modo solo recuperación)\n")
            thread_id = thread or wiki.ids.new_thread_id()
            if not debug:
                return await wiki.chat.ask(workspace, thread_id, question)
            final: dict[str, Any] = {}
            async for event in wiki.chat.stream(workspace, thread_id, question, debug=True):
                if event["type"] == "final":
                    final = event
                else:
                    _print_debug(event, full)
            typer.echo("═" * 72 + "\n")
            if final.get("trace_file"):
                typer.echo(f"(volcado completo: {final['trace_file']})\n")
            return final

        result: dict[str, Any] = run(go)
        typer.echo(result["answer"])
        if result["citations"]:
            typer.echo("\nFuentes:")
            for c in result["citations"]:
                loc = _locator_text(c["locator"])
                flag = "" if c["verification"] == "verified" else "  ⚠️ sin verificar"
                section = c["section"] or "—"
                typer.echo(f"  [{c['chunk_id']}] {c['title']} · {section} · {loc}{flag}")
        for warning in result["warnings"] or []:
            typer.echo(f"⚠️  {warning}")
        if show_trace:
            for step in result["trace"] or []:
                typer.echo(f"  · {step['tool']}({step['args']}) → {step['status']}")
        typer.echo(f"\n(conversación: {result['thread_id']})")
        if result.get("run_id"):
            typer.echo(f"(traza: uv run wiki trace {result['run_id']})")

    @app.command()
    def mcp(
        transport: Annotated[str, typer.Option(help="stdio | http")] = "stdio",
        host: Annotated[str, typer.Option(help="Con http: interfaz.")] = "127.0.0.1",
        port: Annotated[int, typer.Option(help="Con http: puerto.")] = 8765,
        workspace: WorkspaceOpt = default_workspace,
    ) -> None:
        """Servidor MCP de solo lectura con las herramientas de consulta (F2-E9)."""
        if transport not in ("stdio", "http"):
            raise typer.BadParameter("transport debe ser 'stdio' o 'http'")

        async def go(wiki: WikiApp) -> None:
            if wiki.query is None:
                raise typer.BadParameter("la aplicación no expone los casos de uso de consulta")
            server = build_mcp_server(
                wiki.query,
                wiki.workspace_exists,
                lambda: [{"workspace_id": w.id, "name": w.name} for w in wiki.workspaces.list()],
                workspace,
            )
            if transport == "stdio":
                await server.run_stdio_async()
            else:
                typer.echo(f"MCP en http://{host}:{port}/mcp (Ctrl+C para salir)", err=True)
                await server.run_streamable_http_async(host=host, port=port)

        run(go)

    @app.command()
    def trace(
        key: Annotated[
            str | None, typer.Argument(help="run_id, thread_id, job_id o request_id.")
        ] = None,
        content: Annotated[
            bool, typer.Option("--content", help="Mostrar el texto (WIKI_TRACE_CONTENT=local).")
        ] = False,
        limit: Annotated[int, typer.Option(help="Sin KEY: cuántas ejecuciones listar.")] = 15,
    ) -> None:
        """Reconstruye una ejecución desde la telemetría local (F2-E2)."""

        async def go(wiki: WikiApp) -> None:
            if wiki.traces is None:
                typer.echo("Telemetría no disponible.")
                return
            if key is None:
                for e in wiki.traces.recent_runs(limit):
                    c = e.get("chunks", {})
                    typer.echo(
                        f"{e.get('ts', '')[:19]}  {e.get('run_id')}  {e.get('model') or 'sin LLM'}"
                        f"  pasos {e.get('steps')}  citados {len(c.get('cited', []))}"
                        f"{'  ⚠️ insuficiente' if e.get('evidence_insufficient') else ''}"
                    )
                return
            events = wiki.traces.events_for(key)
            if not events:
                typer.echo(f"Sin eventos para {key}.")
                return
            first = datetime.fromisoformat(events[0]["ts"])
            for e in events:
                offset = (datetime.fromisoformat(e["ts"]) - first).total_seconds() * 1000
                duration = (
                    f"{e['duration_ms']:>8.1f}ms" if e.get("duration_ms") is not None else " " * 10
                )
                icon = _STATUS_ICONS.get(e.get("status", ""), "?")
                code = f" [{e['error_code']}]" if e.get("error_code") else ""
                typer.echo(
                    f"+{offset:>8.0f}ms {duration} {icon} {e['event']:<17} {_trace_detail(e)}{code}"
                )
                if content and e.get("content"):
                    typer.echo(_clip(json.dumps(e["content"], ensure_ascii=False, indent=2), False))

        run(go)

    @app.command()
    def sync(workspace: WorkspaceOpt = default_workspace) -> None:
        """Detecta ediciones manuales en la bóveda y las publica como versión nueva (F2-E4)."""

        async def go(wiki: WikiApp) -> None:
            report = await wiki.sync_edits(workspace)
            for alert in report.scan.source_alerts:
                typer.echo(f"🚨 {alert}")
            for doc_id in report.scan.already_queued:
                typer.echo(f"⏸️  {doc_id}: esa edición ya tiene un trabajo (ver `wiki jobs`)")
            if not report.enqueued:
                typer.echo("Sin ediciones nuevas.")
                return
            for job_id in report.enqueued:
                outcome = await wiki.resume_job(job_id)
                icon = _STATE_ICONS.get(outcome.state, "•")
                typer.echo(f"{icon} {job_id}: {outcome.state.value}")

        run(go)

    @app.command()
    def vault(workspace: WorkspaceOpt = default_workspace) -> None:
        """Regenera la bóveda Obsidian: propiedades, bloques generados e index.md (F2-E3)."""

        async def go(wiki: WikiApp) -> None:
            report = wiki.refresh_vault(workspace)
            typer.echo(
                f"{report.pages} páginas, {report.written} reescritas, {report.notes} notas."
            )
            for doc_id, reason in report.skipped:
                typer.echo(f"⏭️  {doc_id}: {reason}")
            for doc_id, keys in report.restored:
                typer.echo(f"↩️  {doc_id}: se restauraron las claves del sistema {', '.join(keys)}")
            for warning in report.warnings:
                typer.echo(f"⚠️  {warning}")
            for link in report.broken_links:
                typer.echo(f"🔗 enlace roto en {link.page}: {link.target}")

        run(go)

    @app.command("validate-corpus")
    def validate_corpus(workspace: WorkspaceOpt = default_workspace) -> None:
        """Valida todos los YAML: esquema, archivos y hashes reales (código ≠ 0 si hay errores)."""

        async def go(wiki: WikiApp) -> bool:
            report = wiki.validate_corpus(workspace)
            for issue in report.issues:
                typer.echo(f"{'❌' if issue.errors else '⚠️ '} {issue.doc_id}")
                for error in issue.errors:
                    typer.echo(f"   - {error}")
                for warning in issue.warnings:
                    typer.echo(f"   - advertencia: {warning}")
            failed = sum(1 for issue in report.issues if issue.errors)
            warned = sum(1 for issue in report.issues if issue.warnings and not issue.errors)
            typer.echo(
                f"{report.checked} documentos revisados, {failed} con errores, "
                f"{warned} solo con advertencias."
            )
            return report.ok

        if not run(go):
            raise typer.Exit(code=1)

    @app.command()
    def reindex(
        workspace: WorkspaceOpt = default_workspace,
        relations_only: Annotated[
            bool,
            typer.Option(
                "--relations-only", help="Solo recalcular las relaciones entre documentos."
            ),
        ] = False,
    ) -> None:
        """Reconstruye el índice BM25 desde el corpus publicado (determinista) y recalcula las
        relaciones (enlaces, wikilinks y similitud léxica) con el corpus completo."""

        async def go(wiki: WikiApp) -> tuple[int, int]:
            return wiki.reindex(workspace, relations_only=relations_only)

        count, related = run(go)
        if not relations_only:
            typer.echo(f"Reindexados {count} documentos.")
        typer.echo(f"Relaciones recalculadas para {related} documentos.")
        typer.echo("Para ver las relaciones nuevas en Obsidian: wiki vault")

    @app.command()
    def summarize(
        doc_ids: Annotated[list[str] | None, typer.Argument(help="DOC-xxxxxx a resumir.")] = None,
        all_pending: Annotated[
            bool, typer.Option("--all", help="Resumir todos los documentos pendientes.")
        ] = False,
        force: Annotated[
            bool, typer.Option("--force", help="Regenerar aunque el resumen esté vigente.")
        ] = False,
        workspace: WorkspaceOpt = default_workspace,
    ) -> None:
        """Resúmenes generados por documento (ADR-030). Sin argumentos solo muestra el estado y no
        carga ningún modelo. Usa WIKI_SUMMARY_MODEL (lento en CPU: minutos por documento)."""

        async def go(wiki: WikiApp) -> None:
            pending = wiki.pending_summaries(workspace)
            if not doc_ids and not all_pending:
                docs = wiki.indexed_documents(workspace)
                for doc in docs:
                    mark = "⏳ pendiente" if doc.doc_id in pending else "✅ vigente"
                    typer.echo(f"{mark}  {doc.doc_id}  {doc.title}")
                model = wiki.summary_config.model_name if wiki.summary_config else ""
                model = model or "— (desactivado)"
                typer.echo(f"\n{len(pending)} pendientes de {len(docs)}. Modelo: {model}")
                return
            targets = list(doc_ids or []) if doc_ids else pending
            if not force:
                targets = [d for d in targets if d in pending]
            if not targets:
                typer.echo("Nada que resumir: todos los resúmenes están vigentes (use --force).")
                return
            if not wiki.summaries_enabled:
                raise DomainError("resúmenes desactivados: defina WIKI_SUMMARY_MODEL")
            assert wiki.summary_config is not None
            typer.echo(
                f"⚠️  Se cargará el modelo {wiki.summary_config.model_name} en el servidor LLM "
                f"para {len(targets)} documento(s)."
            )
            for doc_id in targets:
                started = time.perf_counter()
                try:
                    result = await wiki.summarize(workspace, doc_id, progress=typer.echo)
                except SummaryError as exc:  # el avance queda guardado: relanzar retoma ahí
                    typer.echo(f"⚠️  {exc}. Vuelva a ejecutar el comando para retomar.")
                    continue
                elapsed = time.perf_counter() - started
                typer.echo(
                    f"✅ {doc_id}: {len(result.passages)} pasajes"
                    f"{', ' + str(len(result.skipped)) + ' omitidos' if result.skipped else ''}"
                    f", resumen del documento {'sí' if result.document else 'no'}"
                    f" ({elapsed / 60:.1f} min)"
                )
            typer.echo("Listo. Recuerde descargar el modelo del servidor LLM (ollama stop …).")

        run(go)

    @app.command("sha256")
    def sha256(path: Annotated[Path, typer.Argument(exists=True, dir_okay=False)]) -> None:
        """Calcula el SHA-256 de un archivo (para --expect-sha256)."""
        typer.echo(hashlib.sha256(path.read_bytes()).hexdigest())

    return app
