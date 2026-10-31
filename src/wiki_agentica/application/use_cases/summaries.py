"""Resúmenes jerárquicos generados (ADR-030): map (un resumen por pasaje) → reduce (documento).

Cada resumen cita fragmentos reales con ``[cNNNN]``; las citas se validan contra el pasaje. Se
guardan como artefacto ``artifacts/<DOC>/v<N>.summaries.json`` (derivado pero costoso: ``reindex``
lo reutiliza sin LLM) y se indexan en una capa aparte que el chat consulta para preguntas amplias.
Nunca se citan.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from wiki_agentica.application import telemetry
from wiki_agentica.application.ports import (
    Clock,
    CorpusStore,
    MetadataStore,
    SearchIndex,
    SummaryHit,
    SummaryIndex,
)
from wiki_agentica.domain.models import Chunk
from wiki_agentica.domain.states import PublicationStatus
from wiki_agentica.domain.summaries import (
    DOCUMENT_LEVEL,
    PASSAGE_LEVEL,
    PROMPT_VERSION,
    ChunkGroup,
    DocumentSummaries,
    PassageSummary,
    accepted,
    group_chunks,
    short_id,
    validate_summary,
)

Progress = Callable[[str], None]
_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)

_SYSTEM = {
    "es": (
        "Eres un asistente que resume documentos con fidelidad estricta. Usa SOLO el texto "
        "dado; no agregues conocimiento externo ni opiniones. Cada afirmación termina con la "
        "cita del fragmento que la respalda, copiada exactamente, p. ej. [c0051]. Escribe en "
        "español, en prosa, sin títulos ni listas."
    ),
    "en": (
        "You summarize documents with strict faithfulness. Use ONLY the given text; add no "
        "outside knowledge or opinions. End every claim with the citation of the fragment that "
        "supports it, copied exactly, e.g. [c0051]. Write in English prose, without headings or"
        " lists."
    ),
}
_PASSAGE = {
    "es": (
        "Documento: «{title}». Sección: {heading}.\n\nResume en 120 a 200 palabras qué enseña, "
        "explica o afirma este pasaje (no qué palabras usa). Cita cada afirmación con "
        "[cNNNN].\n\n{body}"
    ),
    "en": (
        "Document: “{title}”. Section: {heading}.\n\nIn 120 to 200 words, summarize what this "
        "passage teaches, explains or claims (not which words it uses). Cite every claim with "
        "[cNNNN].\n\n{body}"
    ),
}
_DOCUMENT = {
    "es": (
        "Documento: «{title}». Estos son los resúmenes de sus pasajes, en orden, con sus "
        "citas.\n\n{body}\n\nEscribe el resumen del DOCUMENTO completo en 200 a 350 palabras: "
        "de qué trata, su tesis o idea central y los puntos principales que la sostienen. "
        "Conserva las citas [cNNNN] de los resúmenes que uses; no inventes citas."
    ),
    "en": (
        "Document: “{title}”. These are the summaries of its passages, in order, with "
        "citations.\n\n{body}\n\nWrite the summary of the WHOLE document in 200 to 350 words: "
        "what it is about, its central thesis and the main points that support it. Keep the "
        "[cNNNN] citations of the summaries you use; do not invent citations."
    ),
}


class SummaryError(RuntimeError):
    pass


class SummaryInterruptedError(SummaryError):
    """Se pidió parar entre pasajes (llegó una ingesta): el documento sigue pendiente."""


@dataclass(frozen=True, slots=True)
class SummaryConfig:
    model_name: str
    max_chars_per_passage: int = 9000
    retries: int = 1
    # Tope de palabras de los resúmenes de pasajes que entran al resumen del documento: con 17
    # pasajes completos (~3000 palabras) Ollama recargó el modelo con más contexto y el sistema
    # lo mató por memoria. ~1800 palabras ≈ 2,7 k tokens: holgado en una ventana de 8 k.
    reduce_max_words: int = 1800


# ------------------------------------------------------------------ estado


def is_current(meta: dict[str, Any], stored: dict[str, Any] | None) -> bool:
    """El artefacto corresponde al cuerpo publicado y a la versión de prompt vigente."""
    return (
        stored is not None
        and stored.get("version") == meta["version"]["number"]
        and stored.get("body_sha256") == meta["content"]["sha256"]
        and stored.get("prompt_version") == PROMPT_VERSION
    )


def pending_summaries(workspace_id: str, metadata: MetadataStore, corpus: CorpusStore) -> list[str]:
    """Documentos publicados sin resumen vigente, en orden de ``doc_id``."""
    pending: list[str] = []
    for meta in metadata.list_all(workspace_id):
        if meta.get("publication", {}).get("status") != PublicationStatus.PUBLISHED.value:
            continue
        stored = corpus.read_summaries(workspace_id, meta["id"], meta["version"]["number"])
        if not is_current(meta, stored):
            pending.append(meta["id"])
    return sorted(pending)


def summary_hits(data: DocumentSummaries, title: str) -> list[SummaryHit]:
    items = ([data.document] if data.document else []) + list(data.passages)
    return [
        SummaryHit(
            doc_id=data.doc_id,
            title=title,
            level=DOCUMENT_LEVEL if item.group_id == "doc" else PASSAGE_LEVEL,
            group_id=item.group_id,
            heading_path=item.heading_path,
            text=item.text,
            cited=item.cited,
            score=0.0,
        )
        for item in items
    ]


def index_stored_summaries(
    workspace_id: str,
    metadata: MetadataStore,
    corpus: CorpusStore,
    summaries: SummaryIndex,
    doc_ids: Sequence[str] | None = None,
) -> int:
    """Indexa los artefactos vigentes sin llamar al LLM (``reindex``). Devuelve cuántos."""
    count = 0
    for meta in metadata.list_all(workspace_id):
        doc_id = meta["id"]
        if doc_ids is not None and doc_id not in doc_ids:
            continue
        if meta.get("publication", {}).get("status") != PublicationStatus.PUBLISHED.value:
            continue
        stored = corpus.read_summaries(workspace_id, doc_id, meta["version"]["number"])
        if not is_current(meta, stored):
            continue
        assert stored is not None
        data = DocumentSummaries.from_dict(stored)
        summaries.publish_summaries(
            workspace_id, doc_id, data.version, summary_hits(data, meta["title"])
        )
        count += 1
    return count


# ------------------------------------------------------------------ generación


def document_chunks(index: SearchIndex, workspace_id: str, doc_id: str) -> list[Chunk]:
    chunks: list[Chunk] = []
    for section_id, _path in index.document_outline(workspace_id, doc_id):
        section = index.get_section(workspace_id, doc_id, section_id)
        if section is not None:
            chunks += index.get_chunks(workspace_id, section.chunk_ids)
    return sorted(chunks, key=lambda c: c.ordinal)


async def _ask(model: BaseChatModel, config: SummaryConfig, system: str, prompt: str) -> str:
    with telemetry.span(
        "llm.call", component="summaries", model=config.model_name, prompt_chars=len(prompt)
    ) as span:
        reply = await model.ainvoke([SystemMessage(system), HumanMessage(prompt)])
        text = reply.content if isinstance(reply.content, str) else str(reply.content)
        span.set(output_chars=len(text))
    return _THINK_RE.sub("", text).strip()


async def _summarize_group(
    model: BaseChatModel, config: SummaryConfig, lang: str, title: str, group: ChunkGroup
) -> tuple[PassageSummary | None, list[str]]:
    allowed = {short_id(c.chunk_id): c.chunk_id for c in group.chunks}
    body = "\n\n".join(f"[{short_id(c.chunk_id)}]\n{c.content}" for c in group.chunks)
    heading = " > ".join(group.heading_path) or "—"
    prompt = _PASSAGE[lang].format(title=title, heading=heading, body=body)
    problems: list[str] = []
    for _attempt in range(config.retries + 1):
        try:
            raw = await _ask(model, config, _SYSTEM[lang], prompt)
        except Exception as exc:  # un pasaje fallido no aborta el documento
            problems = [f"LLM: {type(exc).__name__}: {exc}"]
            continue
        text, cited, problems = validate_summary(raw, allowed)
        if accepted(problems):
            summary = PassageSummary(
                group.group_id, group.chunk_ids, group.heading_path, text, cited
            )
            return summary, problems
    return None, problems


async def summarize_document(
    workspace_id: str,
    doc_id: str,
    *,
    metadata: MetadataStore,
    corpus: CorpusStore,
    index: SearchIndex,
    summaries: SummaryIndex,
    model: BaseChatModel,
    clock: Clock,
    config: SummaryConfig,
    progress: Progress | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> DocumentSummaries:
    """Genera, guarda e indexa los resúmenes de la versión publicada de ``doc_id``."""
    say = progress or (lambda _msg: None)
    meta = metadata.read(workspace_id, doc_id)
    if meta is None or meta.get("publication", {}).get("status") != "published":
        raise ValueError(f"{doc_id} no está publicado")
    title, version = meta["title"], int(meta["version"]["number"])
    lang = "en" if meta["content"].get("language") == "en" else "es"
    chunks = document_chunks(index, workspace_id, doc_id)
    if not chunks:
        raise ValueError(f"{doc_id} no tiene fragmentos indexados")
    groups = group_chunks(chunks, config.max_chars_per_passage)
    say(f"{doc_id} «{title}»: {len(chunks)} fragmentos en {len(groups)} pasajes")

    # Avance guardado de un intento anterior (corte por memoria, apagado…): se retoma ahí.
    body_sha = meta["content"]["sha256"]
    done = _resume(
        corpus.read_summaries(workspace_id, doc_id, version, partial=True), body_sha, groups
    )
    if done:
        say(f"  retomando: {len(done)} pasajes ya resumidos en un intento anterior")
    passages: list[PassageSummary] = []
    skipped: list[str] = []
    durations: list[float] = []
    for n, group in enumerate(groups, start=1):
        if group.group_id in done:
            passages.append(done[group.group_id])
            continue
        if should_stop is not None and should_stop():
            raise SummaryInterruptedError(
                f"{doc_id}: interrumpido antes del pasaje {group.group_id}"
            )
        started = time.perf_counter()
        summary, problems = await _summarize_group(model, config, lang, title, group)
        took = time.perf_counter() - started
        durations.append(took)
        left = sum(1 for g in groups[n:] if g.group_id not in done) + 1  # + resumen final
        eta = f"faltan ~{left * sum(durations) / len(durations) / 60:.0f} min"
        if summary is None:
            skipped.append(group.group_id)
            reason = "; ".join(problems)
            say(f"  [{n}/{len(groups)}] {group.group_id} omitido ({took:.0f} s, {eta}): {reason}")
            continue
        passages.append(summary)
        corpus.write_summaries(  # guardar en cada paso: un corte no pierde lo hecho
            workspace_id,
            doc_id,
            version,
            {
                "body_sha256": body_sha,
                "prompt_version": PROMPT_VERSION,
                "passages": [p.to_dict() for p in passages],
            },
            partial=True,
        )
        cites = len(summary.cited)
        say(f"  [{n}/{len(groups)}] {group.group_id} listo ({took:.0f} s, {cites} citas, {eta})")

    if not passages:  # sin artefacto: el documento sigue pendiente y se reintenta más tarde
        raise SummaryError(f"{doc_id}: ningún pasaje produjo un resumen válido")
    document: PassageSummary | None = None
    if passages:
        started = time.perf_counter()
        allowed = {short_id(c.chunk_id): c.chunk_id for c in chunks}
        body = reduce_input(passages, config.reduce_max_words)
        prompt = _DOCUMENT[lang].format(title=title, body=body)
        for _attempt in range(config.retries + 1):
            try:
                raw = await _ask(model, config, _SYSTEM[lang], prompt)
            except Exception as exc:
                say(f"  documento: error del LLM ({type(exc).__name__}: {exc})")
                continue
            text, cited, problems = validate_summary(raw, allowed, min_words=60, max_words=800)
            if accepted(problems):
                document = PassageSummary("doc", tuple(allowed.values()), (), text, cited)
                break
            say(f"  documento: rechazado ({'; '.join(problems)})")
        state = "listo" if document else "omitido"
        say(f"  resumen del documento {state} ({time.perf_counter() - started:.0f} s)")
    if document is None:  # sin él no se da por terminado: el avance queda guardado
        raise SummaryError(f"{doc_id}: falló el resumen del documento; se reintentará")

    data = DocumentSummaries(
        doc_id=doc_id,
        version=version,
        body_sha256=meta["content"]["sha256"],
        model=config.model_name,
        created_at=clock.now().isoformat(),
        document=document,
        passages=tuple(passages),
        skipped=tuple(skipped),
    )
    corpus.write_summaries(workspace_id, doc_id, version, data.to_dict())
    corpus.discard_partial_summaries(workspace_id, doc_id, version)
    summaries.publish_summaries(workspace_id, doc_id, version, summary_hits(data, title))
    return data


def reduce_input(passages: Sequence[PassageSummary], max_words: int) -> str:
    """Resúmenes de pasajes para el paso final, recortados por igual si exceden ``max_words``
    (se conserva el comienzo de cada uno, donde suele estar la idea principal)."""
    per_passage = max(40, max_words // max(1, len(passages)))
    parts = []
    for p in passages:
        words = p.text.split()
        text = " ".join(words[:per_passage]) + (" …" if len(words) > per_passage else "")
        parts.append(f"({' > '.join(p.heading_path) or '—'}) {text}")
    return "\n\n".join(parts)


def _resume(
    partial: dict[str, Any] | None, body_sha256: str, groups: Sequence[ChunkGroup]
) -> dict[str, PassageSummary]:
    """Pasajes ya resumidos que siguen siendo válidos: mismo cuerpo, mismo prompt y mismo corte
    en pasajes (si cambió el tamaño de pasaje, se empieza de nuevo)."""
    if (
        not partial
        or partial.get("body_sha256") != body_sha256
        or partial.get("prompt_version") != PROMPT_VERSION
    ):
        return {}
    current = {g.group_id: g.chunk_ids for g in groups}
    done: dict[str, PassageSummary] = {}
    for raw in partial.get("passages", []):
        item = PassageSummary.from_dict(raw)
        if current.get(item.group_id) == item.chunk_ids:
            done[item.group_id] = item
    return done
