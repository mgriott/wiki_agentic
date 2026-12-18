"""Nodos del grafo de chat (§18.2): prepare → agent ⇄ tools → verify_citations → finalize."""

from __future__ import annotations

import contextlib
import json
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    BaseMessage,
    HumanMessage,
    RemoveMessage,
    SystemMessage,
    ToolCall,
    ToolMessage,
    trim_messages,
)
from langgraph.config import get_config, get_stream_writer

from wiki_agentica.application import telemetry
from wiki_agentica.application.chat.budget import compact_turn, fit_result
from wiki_agentica.application.chat.prefetch import balance, plan_reads
from wiki_agentica.application.chat.prompts import (
    FORCE_ANSWER_PROMPT,
    INSUFFICIENT_MARKER,
    MISSING_CITATIONS_PROMPT,
    REPAIR_PROMPT,
    system_prompt,
)
from wiki_agentica.application.chat.query import QueryService
from wiki_agentica.application.chat.state import ChatState
from wiki_agentica.application.chat.tools import TOOL_SCHEMAS, make_dispatcher, to_tool_content
from wiki_agentica.application.projects import ProjectService
from wiki_agentica.domain.errors import NotFoundError
from wiki_agentica.domain.identifiers import find_chunk_ids

INTERNAL = {"internal": True}  # mensajes de control (reparación) que la UI no muestra
PREFETCH = {"prefetch": True}  # llamadas a herramientas hechas por el sistema, no por el modelo
LLM_DOWN_WARNING = "el LLM no respondió ({error}); respuesta en modo sin LLM"
EMPTY_ANSWER = (
    "No hay documentos publicados en este workspace todavía. "
    "Sube un documento y, cuando esté publicado, vuelve a preguntar."
)


@dataclass(frozen=True, slots=True)
class ChatDeps:
    query: QueryService
    model: BaseChatModel | None
    max_steps: int = 6
    history_messages: int = 30
    # Memoria de un hilo de proyecto (ADR-041): caracteres de preguntas y respuestas anteriores
    # que se reenvían al modelo (las más recientes primero). 0 = sin memoria.
    memory_chars: int = 6000
    max_tool_chars: int = 6000  # por resultado de herramienta
    max_turn_chars: int = 14000  # mensajes del turno actual (≈ 4 000 tokens)
    model_retries: int = 2  # reintentos ante llamadas a herramienta mal formadas
    # Búsqueda previa (F2-E6): buscar con la pregunta y leer los mejores fragmentos antes de la
    # primera llamada al LLM. 0 lecturas = solo la búsqueda.
    prefetch: bool = False
    prefetch_search_k: int = 5
    prefetch_read: int = 2
    # Proyectos (ADR-038): alcance de documentos, contexto, políticas y notas por turno. ``None`` =
    # el chat no admite proyectos (CLI, MCP, evaluación).
    projects: ProjectService | None = None
    # Configuración efectiva (proveedor, modelo, ventana, límites) que se registra en cada
    # ejecución con depuración activa; ``context_window`` en tokens si se conoce.
    run_info: Mapping[str, Any] = field(default_factory=dict)


def _text(message: BaseMessage) -> str:
    return message.text if isinstance(message.text, str) else str(message.content)


def _is_generation_parse_error(exc: Exception) -> bool:
    text = f"{exc} {getattr(exc, 'body', '')}".lower()
    return "tool_use_failed" in text or "failed_generation" in text or "parsing failed" in text


def _describe(exc: Exception) -> str:
    return f"{type(exc).__name__}: {str(exc)[:200]}"


def estimate_tokens(chars: int) -> int:
    """Estimación conservadora: medido con qwen3 sobre español + JSON de herramientas,
    ~2,4 caracteres por token (11 240 caracteres → ~4700 tokens en Ollama)."""
    return round(chars / 2.5)


def _emit(event: dict[str, Any]) -> None:
    with contextlib.suppress(RuntimeError):  # fuera de un contexto con streaming
        get_stream_writer()(event)


def _debugging() -> bool:
    """Modo depuración por petición (``configurable.debug``): emite lo que ve el LLM."""
    with contextlib.suppress(RuntimeError):
        return bool(get_config().get("configurable", {}).get("debug"))
    return False


def dump_messages(messages: Sequence[BaseMessage]) -> list[dict[str, Any]]:
    """Serializa el contexto exacto enviado al modelo (rol, texto y llamadas a herramientas)."""
    out: list[dict[str, Any]] = []
    for message in messages:
        item: dict[str, Any] = {"role": message.type, "content": _text(message)}
        if isinstance(message, AIMessage) and message.tool_calls:
            item["tool_calls"] = [
                {"name": c["name"], "args": c["args"]} for c in message.tool_calls
            ]
        if isinstance(message, ToolMessage):
            item["name"] = message.name
        out.append(item)
    return out


class ChatNodes:
    def __init__(self, deps: ChatDeps) -> None:
        self.d = deps

    # -------------------------------------------------------------- prepare

    def _project_state(self, state: ChatState) -> dict[str, Any]:
        """Alcance y orientación del proyecto del hilo, releídos en cada turno (así una edición
        del proyecto, sus políticas o sus notas aplica de inmediato). Vacío si no es un proyecto."""
        project_id = state.get("project_id")
        if not project_id or self.d.projects is None:
            return {}
        try:
            ctx = self.d.projects.context(project_id)
        except NotFoundError:  # el proyecto se borró: no hay nada que consultar
            return {"allowed_docs": [], "project_context": {}, "strict_citations": True}
        project = ctx.project
        return {
            "allowed_docs": list(project.doc_ids),
            "project_context": {
                "name": project.name,
                "topic": project.topic,
                "context": project.context,
                "policies": [{"title": p.title, "text": p.text} for p in ctx.policies],
                "notes": [n.text for n in ctx.notes],
            },
            "strict_citations": ctx.strict_citations,
        }

    def _q(self, state: ChatState) -> QueryService:
        """Consulta limitada a los documentos del proyecto (si el hilo es de un proyecto)."""
        allowed = state.get("allowed_docs")
        if allowed is None:
            return self.d.query
        return replace(self.d.query, allowed=frozenset(allowed))

    async def prepare(self, state: ChatState) -> dict[str, Any]:
        project = self._project_state(state)
        scoped: ChatState = {**state, **project}  # type: ignore[typeddict-item]
        documents = self._q(scoped).list_documents(state["workspace_id"])
        if _debugging():
            _emit({"type": "debug_run_config", **self.d.run_info})
        return {
            **project,
            "documents": documents,
            "tool_steps": 0,
            "repair_attempts": 0,
            "turn_start": len(state["messages"]) - 1,
            "answer": "",
            "citations": [],
            "unsupported_citations": [],
            "evidence_insufficient": False,
            "warnings": [],
            "trace": [],
            "llm_error": "",
        }

    def route_prepare(self, state: ChatState) -> str:
        if not state["documents"]:
            return "respond_empty"
        if self.d.model is None:
            return "retrieve_only"
        return "prefetch" if self.d.prefetch else "agent"

    async def respond_empty(self, state: ChatState) -> dict[str, Any]:
        self._emit_answer(state, EMPTY_ANSWER, [], [], [], True, ["workspace sin documentos"])
        return {
            "messages": [AIMessage(EMPTY_ANSWER)],
            "answer": EMPTY_ANSWER,
            "evidence_insufficient": True,
        }

    # -------------------------------------------------------------- agente

    def _context(self, state: ChatState) -> list[BaseMessage]:
        messages: list[AnyMessage] = state["messages"]
        start = state.get("turn_start", 0)
        if state.get("project_context"):
            history = self._thread_memory(messages[:start])
        else:
            history = trim_messages(
                messages[:start],
                max_tokens=self.d.history_messages,
                token_counter=len,
                strategy="last",
                start_on="human",
                include_system=False,
            )
        original = messages[start:]
        turn = compact_turn(original, self.d.max_turn_chars)
        compacted = [o for o, t in zip(original, turn, strict=True) if o is not t]
        if compacted:
            ids = [i for m in compacted for i in find_chunk_ids(_text(m))]
            telemetry.stats()["truncated"].update(ids)
            telemetry.emit(
                "context.truncate",
                component="chat.context",
                cause="compact_turn",
                before_chars=sum(len(_text(m)) for m in original),
                after_chars=sum(len(_text(m)) for m in turn),
                messages=len(compacted),
                dropped_chunk_ids=ids,
            )
        prompt = system_prompt(state["documents"], project=state.get("project_context") or None)
        return [SystemMessage(prompt), *history, *turn]

    def _thread_memory(self, prior: Sequence[BaseMessage]) -> list[BaseMessage]:
        """Memoria del hilo (ADR-041): pregunta y respuesta final de cada turno anterior, sin las
        llamadas a herramientas ni sus resultados. Las respuestas conservan sus citas; el modelo
        construye sobre ellas, pero no son evidencia (para afirmar, se cita el fragmento)."""
        pairs: list[dict[str, str]] = []  # {"q": pregunta, "a": respuesta final (si ya hay)}
        for message in prior:
            if isinstance(message, HumanMessage) and not message.additional_kwargs.get("internal"):
                pairs.append({"q": _text(message)})
            elif isinstance(message, AIMessage) and not message.tool_calls and pairs:
                text = _text(message)
                if text:  # la última respuesta del turno (la ya reparada) es la válida
                    pairs[-1]["a"] = text
        kept: list[tuple[str, str]] = []
        used = 0
        for pair in reversed(pairs):
            if "a" not in pair:
                continue
            used += len(pair["q"]) + len(pair["a"])
            if used > self.d.memory_chars:
                break
            kept.append((pair["q"], pair["a"]))
        out: list[BaseMessage] = []
        for question, answer in reversed(kept):
            out += [HumanMessage(question), AIMessage(answer)]
        return out

    async def _invoke(self, model: Any, context: list[BaseMessage]) -> BaseMessage:
        """Reintenta cuando el proveedor no pudo interpretar la salida del modelo
        (p. ej. Groq ``tool_use_failed`` / "Parsing failed"): es intermitente."""
        debug = _debugging()
        if debug:
            chars = sum(len(_text(m)) for m in context)
            _emit(
                {
                    "type": "debug_llm_input",
                    "chars": chars,
                    "est_tokens": estimate_tokens(chars),
                    "context_window": self.d.run_info.get("context_window"),
                    "messages": dump_messages(context),
                }
            )
        self._emit_context(context)
        info = self.d.run_info
        for attempt in range(self.d.model_retries + 1):
            with telemetry.span(
                "llm.call",
                component=f"llm.{info.get('provider', '?')}",
                provider=info.get("provider"),
                model=info.get("model"),
                attempt=attempt + 1,
            ) as call:
                try:
                    response: BaseMessage = await model.ainvoke(context)
                except Exception as exc:
                    retry = _is_generation_parse_error(exc) and attempt < self.d.model_retries
                    call.fail(exc, status="functional_error" if retry else "infra_error")
                    if not retry:
                        raise
                    _emit({"type": "retry", "reason": "salida del modelo no interpretable"})
                    continue
                usage = getattr(response, "usage_metadata", None) or {}
                calls = getattr(response, "tool_calls", None) or []
                call.set(
                    input_tokens=usage.get("input_tokens"),
                    output_tokens=usage.get("output_tokens"),
                    tool_calls=[c["name"] for c in calls],
                )
                call.attach(output=dump_messages([response])[0])
                if debug:
                    _emit({"type": "debug_llm_output", "message": dump_messages([response])[0]})
                return response
        raise AssertionError("inalcanzable")

    def _emit_context(self, context: list[BaseMessage]) -> None:
        parts: dict[str, int] = {"system": 0, "history": 0, "turn": 0, "tool_results": 0}
        for message in context:
            size = len(_text(message))
            if isinstance(message, SystemMessage):
                parts["system"] += size
            elif isinstance(message, ToolMessage):
                parts["tool_results"] += size
            else:
                parts["turn"] += size
        chars = sum(parts.values())
        window = self.d.run_info.get("context_window")
        tokens = estimate_tokens(chars)
        telemetry.emit(
            "context.assemble",
            status="functional_error" if window and tokens > window else "ok",
            component="chat.context",
            messages=len(context),
            chars=chars,
            est_tokens=tokens,
            chars_by_part=parts,
            context_window=window,
            content={"messages": dump_messages(context)},
        )

    async def agent(self, state: ChatState) -> dict[str, Any]:
        assert self.d.model is not None
        model = self.d.model.bind_tools(TOOL_SCHEMAS)
        try:
            response = await self._invoke(model, self._context(state))
        except Exception as exc:  # proveedor caído, OOM, timeout…: degradar, no cortar el chat
            return {"llm_error": _describe(exc)}
        return {"messages": [response]}

    def route_agent(self, state: ChatState) -> str:
        if state.get("llm_error"):
            return "retrieve_only"
        last = state["messages"][-1]
        if isinstance(last, AIMessage) and last.tool_calls:
            return "tools" if state.get("tool_steps", 0) < self.d.max_steps else "force_answer"
        return "verify_citations"

    async def tools(self, state: ChatState) -> dict[str, Any]:
        last = state["messages"][-1]
        assert isinstance(last, AIMessage)
        messages, evidence, trace = self._execute(
            last.tool_calls, state["workspace_id"], list(state.get("trace", [])), self._q(state)
        )
        return {
            "messages": messages,
            "evidence": evidence,
            "tool_steps": state.get("tool_steps", 0) + 1,
            "trace": trace,
        }

    # -------------------------------------------------------------- búsqueda previa

    async def prefetch(self, state: ChatState) -> dict[str, Any]:
        """Busca con la pregunta y lee los mejores fragmentos **antes** de la primera llamada al
        LLM (F2-E6). Los modelos chicos tienden a responder "no hay información" sin buscar; así
        arrancan siempre con evidencia. Se registra como llamadas a herramientas normales, así que
        el modelo puede seguir buscando y las citas se verifican igual."""
        question = _text(state["messages"][state.get("turn_start", -1)])
        ws = state["workspace_id"]
        query = self._q(state)
        search = AIMessage(
            "",
            tool_calls=[
                {
                    "name": "search_knowledge",
                    "args": {"query": question, "top_k": self.d.prefetch_search_k},
                    "id": "prefetch-search",
                }
            ],
            additional_kwargs=PREFETCH,
        )
        found_messages, evidence, trace = self._execute(search.tool_calls, ws, [], query)
        messages: list[AnyMessage] = [search, *found_messages]
        # Pregunta que NOMBRA documentos (ADR-032): una búsqueda acotada a cada uno, para que el
        # modelo vea resultados de todos y no responda con el que más pesa en el ranking.
        named = query.named_documents(ws, question)
        if named:
            per_doc = AIMessage(
                "",
                tool_calls=[
                    {
                        "name": "search_knowledge",
                        "args": {"query": question, "top_k": 3, "doc_ids": [doc_id]},
                        "id": f"prefetch-search-{doc_id}",
                    }
                    for doc_id in named
                ],
                additional_kwargs=PREFETCH,
            )
            per_doc_messages, per_doc_evidence, trace = self._execute(
                per_doc.tool_calls, ws, trace, query
            )
            messages += [per_doc, *per_doc_messages]
            evidence |= per_doc_evidence
        # Resumen generado más pertinente (ADR-030): orienta en preguntas amplias y añade una
        # lectura, la del fragmento que más cita, para que la evidencia citable sea texto real.
        summaries: list[dict[str, Any]] = []
        if query.summaries is not None:
            overview = AIMessage(
                "",
                tool_calls=[
                    {
                        "name": "orientation",
                        "args": {"query": question},
                        "id": "prefetch-summary",
                    }
                ],
                additional_kwargs=PREFETCH,
            )
            summary_messages, _none, summary_trace = self._execute(
                overview.tool_calls, ws, trace, query
            )
            try:
                found = json.loads(_text(summary_messages[0])) if summary_messages else []
            except ValueError:  # resultado de error en texto plano
                found = []
            if isinstance(found, list) and found and all(isinstance(f, dict) for f in found):
                summaries, trace = found, summary_trace
                messages += [overview, *summary_messages]
        # la evidencia conserva el orden del ranking (dict ordenado por inserción)
        ranked = [k for k, v in evidence.items() if not v.get("full")]
        if named:
            ranked = balance(ranked, named)
        to_read, extra = plan_reads(ranked, summaries, self.d.prefetch_read)
        calls = [
            {
                "name": "read_passage",
                "args": {"chunk_id": c, "before": 0, "after": 1},
                "id": f"prefetch-read-{i}",
            }
            for i, c in enumerate(to_read)
        ]
        calls += [
            {
                "name": "read_passage",
                "args": {"chunk_id": c, "before": 0, "after": 0},
                "id": f"prefetch-read-summary-{i}",
            }
            for i, c in enumerate(extra)
        ]
        if calls:
            read = AIMessage("", tool_calls=calls, additional_kwargs=PREFETCH)
            read_messages, read_evidence, trace = self._execute(read.tool_calls, ws, trace, query)
            messages += [read, *read_messages]
            evidence |= read_evidence
        return {"messages": messages, "evidence": evidence, "trace": trace}

    def _execute(
        self,
        tool_calls: Sequence[ToolCall],
        workspace_id: str,
        trace: list[dict[str, Any]],
        query: QueryService,
    ) -> tuple[list[ToolMessage], dict[str, dict[str, Any]], list[dict[str, Any]]]:
        dispatcher = make_dispatcher(query, workspace_id)
        messages: list[ToolMessage] = []
        evidence: dict[str, dict[str, Any]] = {}
        for call in tool_calls:
            name, args = call["name"], call.get("args") or {}
            _emit({"type": "tool_call", "name": name, "args": args})
            handler = dispatcher.get(name)
            started = time.perf_counter()
            error_code = None
            try:
                if handler is None:
                    error_code = "TOOL_UNKNOWN"
                    raise ValueError(f"herramienta desconocida: {name}")
                result, found = handler(args)
                raw_content = to_tool_content(result)
                content = to_tool_content(fit_result(result, self.d.max_tool_chars))
                self._track_tool(name, result, found, raw_content, content)
                if _debugging():
                    raw = to_tool_content(result)
                    _emit(
                        {
                            "type": "debug_tool_result",
                            "name": name,
                            "args": args,
                            "raw_chars": len(raw),
                            "sent_chars": len(content),
                            "dropped_chunk_ids": [k for k in found if k not in content],
                            "content": content,
                        }
                    )
                # solo es evidencia lo que el modelo realmente vio tras el recorte
                found = {k: v for k, v in found.items() if k in content}
                evidence |= found
                status = "ok"
            except Exception as exc:  # el error vuelve al modelo como resultado
                content = to_tool_content({"error": str(exc)})
                found, status = {}, "error"
                error_code = error_code or "TOOL_BAD_ARGS"
            if status == "ok" and '"error"' in content[:12]:
                status, error_code = "error", "TOOL_NOT_FOUND"  # p. ej. una sección inexistente
            telemetry.emit(
                "tool.call",
                status="ok" if status == "ok" else "functional_error",
                duration_ms=(time.perf_counter() - started) * 1000,
                component="chat.tools",
                tool=name,
                args_ref=telemetry.ref(json.dumps(args, sort_keys=True, ensure_ascii=False)),
                evidence_count=len(found),
                error_code=error_code,
                content={"args": args},
            )
            messages.append(ToolMessage(content, tool_call_id=call["id"] or name, name=name))
            trace.append({"tool": name, "args": args, "status": status, "evidence": len(found)})
            _emit({"type": "tool_result", "name": name, "status": status, "evidence": len(found)})
        return messages, evidence, trace

    def _track_tool(
        self, name: str, result: Any, found: dict[str, Any], raw: str, sent: str
    ) -> None:
        """Acumula, para ``chat.answer``, qué fragmentos se recuperaron, entregaron o recortaron."""
        run = telemetry.stats()
        dropped = [k for k in found if k not in sent]
        if name == "search_knowledge":
            run["retrieved"].update(k for k in found if k in sent)
        elif name in ("read_passage", "get_section") and isinstance(result, dict):
            delivered = [c["chunk_id"] for c in result.get("chunks", []) if c["chunk_id"] in sent]
            run["delivered"].update(delivered)
        if len(raw) != len(sent) or dropped:
            run["truncated"].update(dropped)
            telemetry.emit(
                "context.truncate",
                component="chat.tools",
                cause="max_tool_chars",
                tool=name,
                before_chars=len(raw),
                after_chars=len(sent),
                dropped_chunk_ids=dropped,
            )

    async def force_answer(self, state: ChatState) -> dict[str, Any]:
        """Máximo de pasos: cerrar llamadas pendientes y pedir respuesta sin herramientas."""
        assert self.d.model is not None
        last = state["messages"][-1]
        pending: list[ToolMessage] = []
        if isinstance(last, AIMessage):
            pending = [
                ToolMessage(
                    to_tool_content({"error": "límite de pasos alcanzado; no se ejecutó"}),
                    tool_call_id=call["id"] or call["name"],
                    name=call["name"],
                )
                for call in last.tool_calls
            ]
        instruction = HumanMessage(FORCE_ANSWER_PROMPT.format(marker=INSUFFICIENT_MARKER))
        context = [*self._context(state), *pending, instruction]
        try:
            response = await self._invoke(self.d.model, context)
        except Exception as exc:
            return {"messages": pending, "llm_error": _describe(exc)}
        return {"messages": [*pending, response], "warnings": ["límite de pasos alcanzado"]}

    def route_force_answer(self, state: ChatState) -> str:
        return "retrieve_only" if state.get("llm_error") else "verify_citations"

    # -------------------------------------------------------------- verificación

    def _answer(self, state: ChatState) -> str:
        for message in reversed(state["messages"]):
            if isinstance(message, AIMessage):
                return _text(message)
        return ""

    async def verify_citations(self, state: ChatState) -> dict[str, Any]:
        """Determinista: cada chunk_id citado debe estar en la evidencia recuperada."""
        answer = self._answer(state)
        evidence = state.get("evidence", {})
        cited = find_chunk_ids(answer)
        unsupported = [c for c in cited if c not in evidence]
        can_repair = state.get("repair_attempts", 0) < 1
        uncited = not cited and evidence and INSUFFICIENT_MARKER.lower() not in answer.lower()
        telemetry.emit(
            "citation.verify",
            status="functional_error" if unsupported or uncited else "ok",
            component="chat.verify",
            cited=len(cited),
            unsupported=unsupported,
            uncited=bool(uncited),
            repair_attempt=state.get("repair_attempts", 0),
        )
        if can_repair and (unsupported or uncited):
            prompt = (
                REPAIR_PROMPT.format(bad=", ".join(unsupported))
                if unsupported
                else MISSING_CITATIONS_PROMPT
            )
            feedback = HumanMessage(prompt, additional_kwargs=INTERNAL)
            return {
                "messages": [feedback],
                "repair_attempts": state.get("repair_attempts", 0) + 1,
                "unsupported_citations": unsupported,
            }
        return {"unsupported_citations": unsupported, "answer": answer}

    def route_verify(self, state: ChatState) -> str:
        last = state["messages"][-1]
        repairing = isinstance(last, HumanMessage) and last.additional_kwargs.get("internal")
        return "agent" if repairing else "finalize"

    # -------------------------------------------------------------- sin LLM

    async def retrieve_only(self, state: ChatState) -> dict[str, Any]:
        """Modo sin LLM (ADR-009): búsqueda directa y fragmentos con sus citas. También es el
        respaldo cuando el LLM configurado falla."""
        question = _text(state["messages"][state.get("turn_start", -1)])
        hits = self._q(state).search_knowledge(state["workspace_id"], question, top_k=5)
        telemetry.stats()["retrieved"].update(h["chunk_id"] for h in hits)
        if not hits:
            answer = f"{INSUFFICIENT_MARKER}: no encontré fragmentos para esa consulta."
        else:
            lines = ["Modo sin LLM: estos son los fragmentos más relevantes.", ""]
            for i, hit in enumerate(hits, 1):
                heading = " > ".join(hit["heading_path"]) or hit["title"]
                lines.append(f"{i}. {hit['title']} — {heading} [{hit['chunk_id']}]")
                lines.append(f"   {hit['snippet']}")
            answer = "\n".join(lines)
        evidence = {
            h["chunk_id"]: {**h, "text": h["snippet"], "section_id": None, "full": False}
            for h in hits
        }
        trace = [
            {
                "tool": "search_knowledge",
                "args": {"query": question},
                "status": "ok",
                "evidence": len(hits),
            }
        ]
        out: dict[str, Any] = {"messages": [AIMessage(answer)], "evidence": evidence}
        out["trace"] = [*state.get("trace", []), *trace]
        if state.get("llm_error"):
            warning = LLM_DOWN_WARNING.format(error=state["llm_error"])
            out["warnings"] = [*state.get("warnings", []), warning]
        return out

    # -------------------------------------------------------------- respuesta final

    def _emit_answer(
        self,
        state: ChatState,
        answer: str,
        cited: Sequence[str],
        citations: Sequence[dict[str, Any]],
        unsupported: Sequence[str],
        insufficient: bool,
        warnings: Sequence[str],
    ) -> None:
        info = self.d.run_info
        telemetry.emit(
            "chat.answer",
            component="chat",
            provider=info.get("provider"),
            model=info.get("model"),
            limits={
                k: info.get(k)
                for k in ("context_window", "max_steps", "max_tool_chars", "max_turn_chars")
            },
            **_emit_answer_fields(telemetry.stats(), cited, state.get("evidence", {})),
            citations={
                "verified": sum(1 for c in citations if c["verification"] == "verified"),
                "unverified": sum(1 for c in citations if c["verification"] != "verified"),
                "unsupported": list(unsupported),
            },
            evidence_insufficient=insufficient,
            uncited_answer=not citations and not insufficient,
            steps=state.get("tool_steps", 0),
            budget_exhausted=any("límite de pasos" in w for w in warnings),
            llm_fallback=bool(state.get("llm_error")),
            warnings=list(warnings),
            content={"answer": answer},
        )

    @staticmethod
    def _replace_answers(state: ChatState, answer: str) -> list[BaseMessage]:
        """Deja en el historial solo la respuesta de reemplazo: las respuestas finales de este
        turno (el intento original y el reparado) se retiran para no verlas ni imitarlas."""
        turn = state["messages"][state.get("turn_start", 0) :]
        finals = [m for m in turn if isinstance(m, AIMessage) and not m.tool_calls and m.id]
        if not finals:
            return []
        *older, last = finals
        assert last.id is not None
        return [
            *(RemoveMessage(id=m.id) for m in older if m.id),
            AIMessage(answer, id=last.id),  # mismo id: reemplaza en su lugar
        ]

    async def finalize(self, state: ChatState) -> dict[str, Any]:
        answer = self._answer(state)
        evidence = state.get("evidence", {})
        cited = find_chunk_ids(answer)
        unsupported = [c for c in cited if c not in evidence]
        insufficient = INSUFFICIENT_MARKER.lower() in answer.lower()
        warnings = list(state.get("warnings", []))
        replaced: list[BaseMessage] = []
        if state.get("strict_citations") and (unsupported or (not cited and not insufficient)):
            # Guardarraíl (ADR-040): sin citas válidas tras la reparación, no se entrega.
            telemetry.emit(
                "guardrail.block",
                status="functional_error",
                component="chat.guardrail",
                rule="strict_citations",
                unsupported=unsupported,
                uncited=not cited,
            )
            answer = blocked_answer(evidence)
            warnings.append(BLOCKED_WARNING)
            cited = find_chunk_ids(answer)
            unsupported = []
            insufficient = True
            replaced = self._replace_answers(state, answer)
        citations = [resolve_citation(evidence[c]) for c in cited if c in evidence]
        if unsupported:
            warnings.append(f"citas sin respaldo en la evidencia: {', '.join(unsupported)}")
        if not citations and not insufficient:
            warnings.append("la respuesta no cita evidencia recuperada")
            insufficient = True
        if any(c["verification"] != "verified" for c in citations):
            warnings.append(
                "se citan documentos cuya fidelidad no está verificada (revisión pendiente)"
            )
        self._emit_answer(state, answer, cited, citations, unsupported, insufficient, warnings)
        return {
            **({"messages": replaced} if replaced else {}),
            "answer": answer,
            "citations": citations,
            "unsupported_citations": unsupported,
            "evidence_insufficient": insufficient,
            "warnings": warnings,
        }


BLOCKED_WARNING = (
    "guardarraíl: la respuesta del modelo no tenía citas válidas y se reemplazó por los "
    "fragmentos recuperados"
)


def blocked_answer(evidence: Mapping[str, Mapping[str, Any]], limit: int = 5) -> str:
    """Respuesta de reemplazo: el marcador de evidencia insuficiente y los fragmentos hallados
    (con su cita real): se lee la fuente en vez de una afirmación sin respaldo."""
    lines = [
        f"{INSUFFICIENT_MARKER}: no pude respaldar una respuesta con citas válidas de los "
        "documentos."
    ]
    for item in list(evidence.values())[:limit]:
        heading = " > ".join(item.get("heading_path") or []) or str(item.get("title", ""))
        snippet = " ".join(str(item.get("snippet") or item.get("text") or "").split())[:300]
        lines.append(f"- {item.get('title', '?')} — {heading} [{item['chunk_id']}]: {snippet}")
    if len(lines) > 1:
        lines.insert(1, "Estos son los fragmentos más cercanos que encontré:")
    return "\n".join(lines)


def _emit_answer_fields(
    run: dict[str, Any], cited: Sequence[str], evidence: dict[str, Any]
) -> dict[str, Any]:
    retrieved = set(run["retrieved"])
    delivered = set(run["delivered"]) | {k for k, v in evidence.items() if v.get("full")}
    return {
        "queries": list(run["queries"]),
        "chunks": {
            "retrieved": sorted(retrieved),
            "delivered": sorted(delivered),
            "truncated": sorted(set(run["truncated"]) - delivered),
            "read_full": sorted(k for k, v in evidence.items() if v.get("full")),
            "cited": list(cited),
        },
    }


def resolve_citation(item: dict[str, Any]) -> dict[str, Any]:
    heading: Sequence[str] = item.get("heading_path") or []
    return {
        "chunk_id": item["chunk_id"],
        "doc_id": item["doc_id"],
        "title": item.get("title", "?"),
        "section": " > ".join(heading),
        "locator": item.get("locator", {"kind": "section"}),
        "verification": item.get("verification", "verified"),
        "verified": True,
        "quote": str(item.get("text", ""))[:400],
    }
