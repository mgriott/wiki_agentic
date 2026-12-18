"""Servicio de chat: ejecuta el grafo por ``thread_id`` y emite eventos para SSE (§19)."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator, Iterator, Sequence
from datetime import datetime
from typing import Any

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph

from wiki_agentica.application import telemetry
from wiki_agentica.application.chat.state import ChatState
from wiki_agentica.application.ports import TraceSink
from wiki_agentica.application.projects import ProjectService

Graph = CompiledStateGraph[ChatState, None, ChatState, ChatState]
FINAL_KEYS = (
    "answer",
    "citations",
    "unsupported_citations",
    "evidence_insufficient",
    "warnings",
    "trace",
)


def _config(thread_id: str, debug: bool = False) -> RunnableConfig:
    configurable: dict[str, Any] = {"thread_id": thread_id}
    if debug:
        configurable["debug"] = True
    return {"configurable": configurable, "recursion_limit": 50}


def _final(state: dict[str, Any], thread_id: str) -> dict[str, Any]:
    return {"thread_id": thread_id, **{k: state.get(k) for k in FINAL_KEYS}}


class ChatService:
    def __init__(
        self,
        graph: Graph,
        traces: TraceSink | None = None,
        projects: ProjectService | None = None,
    ) -> None:
        self.graph = graph
        self.traces = traces
        self.projects = projects

    def _input(self, workspace_id: str, message: str, project_id: str | None = None) -> ChatState:
        state: ChatState = {"messages": [HumanMessage(message)], "workspace_id": workspace_id}
        if project_id:
            state["project_id"] = project_id
        return state

    def _record(
        self, project_id: str | None, thread_id: str, message: str, final: dict[str, Any]
    ) -> None:
        """Guarda el turno terminado en el hilo del proyecto (ADR-038). Un fallo al guardar no
        debe perder la respuesta: se registra y el chat sigue."""
        if not project_id or self.projects is None:
            return
        try:
            self.projects.record_turn(
                project_id,
                thread_id,
                message,
                str(final.get("answer") or ""),
                list(final.get("citations") or []),
                list(final.get("warnings") or []),
                bool(final.get("evidence_insufficient")),
            )
        except Exception as exc:
            telemetry.emit(
                "project.record_failed",
                status="infra_error",
                component="chat.projects",
                error=type(exc).__name__,
            )

    @contextlib.contextmanager
    def _run(self, workspace_id: str, thread_id: str) -> Iterator[telemetry.Span]:
        """Correlación de un turno del chat (F2-E2): ``run_id``, acumulador y ``graph.run``."""
        run_id = telemetry.new_run_id()
        with (
            telemetry.bind(run_id=run_id, thread_id=thread_id, workspace_id=workspace_id),
            telemetry.run_stats(),
            telemetry.span("graph.run", component="graph.chat", graph="chat") as span,
        ):
            yield span

    async def ask(
        self, workspace_id: str, thread_id: str, message: str, project_id: str | None = None
    ) -> dict[str, Any]:
        with self._run(workspace_id, thread_id):
            run_id = telemetry.current()["run_id"]
            state = await self.graph.ainvoke(
                self._input(workspace_id, message, project_id), _config(thread_id)
            )
        final = _final(dict(state), thread_id)
        self._record(project_id, thread_id, message, final)
        return {**final, "run_id": run_id}

    async def stream(
        self,
        workspace_id: str,
        thread_id: str,
        message: str,
        debug: bool = False,
        project_id: str | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Eventos: ``node``, ``tool_call``, ``tool_result``, ``token``, ``final``.

        Con ``debug``: ``debug_run_config``, ``debug_llm_input`` (contexto exacto enviado al
        modelo), ``debug_llm_output`` y ``debug_tool_result`` (resultado tras el recorte). Si hay
        un ``TraceSink``, la ejecución completa se vuelca y ``final`` incluye ``trace_file``."""
        if not debug:
            async for event in self._events(workspace_id, thread_id, message, debug, project_id):
                yield event
            return
        recorded: list[dict[str, Any]] = [
            {"type": "debug_question", "workspace_id": workspace_id, "message": message}
        ]
        try:
            async for event in self._events(workspace_id, thread_id, message, debug, project_id):
                if event["type"] == "final":
                    recorded.append(event)
                    event = {**event, "trace_file": self._dump(thread_id, recorded)}
                elif event["type"] != "token":
                    recorded.append(event)
                yield event
        except Exception as exc:
            recorded.append({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
            self._dump(thread_id, recorded)
            raise

    def _dump(self, thread_id: str, events: list[dict[str, Any]]) -> str | None:
        return self.traces.write(thread_id, events) if self.traces else None

    async def _events(
        self,
        workspace_id: str,
        thread_id: str,
        message: str,
        debug: bool,
        project_id: str | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        with self._run(workspace_id, thread_id):
            run_id = telemetry.current()["run_id"]
            async for event in self._graph_events(
                workspace_id, thread_id, message, debug, project_id
            ):
                if event["type"] == "final":
                    event = {**event, "run_id": run_id}
                    self._record(project_id, thread_id, message, event)
                yield event

    async def _graph_events(
        self,
        workspace_id: str,
        thread_id: str,
        message: str,
        debug: bool,
        project_id: str | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        async for mode, payload in self.graph.astream(
            self._input(workspace_id, message, project_id),
            _config(thread_id, debug),
            stream_mode=["updates", "messages", "custom"],
        ):
            if mode == "updates" and isinstance(payload, dict):
                for node in payload:
                    yield {"type": "node", "node": node}
            elif mode == "custom" and isinstance(payload, dict):
                yield payload
            elif mode == "messages" and isinstance(payload, tuple):
                chunk, meta = payload
                node = meta.get("langgraph_node") if isinstance(meta, dict) else None
                if isinstance(chunk, AIMessageChunk) and node in ("agent", "force_answer"):
                    text = chunk.text if isinstance(chunk.text, str) else ""
                    if text:
                        yield {"type": "token", "text": text}
        snapshot = await self.graph.aget_state(_config(thread_id))
        yield {"type": "final", **_final(dict(snapshot.values), thread_id)}

    async def prune_threads(self, thread_ids: Sequence[str], older_than: datetime) -> int:
        """Borra los hilos del chat sin actividad desde ``older_than`` (retención, ADR-019)."""
        checkpointer = self.graph.checkpointer
        if not isinstance(checkpointer, BaseCheckpointSaver):
            return 0
        removed = 0
        for thread_id in thread_ids:
            latest = await checkpointer.aget_tuple(_config(thread_id))
            if latest is None:
                continue
            last = datetime.fromisoformat(str(latest.checkpoint["ts"]))
            if last < older_than:
                await checkpointer.adelete_thread(thread_id)
                removed += 1
        return removed

    async def delete_thread_state(self, thread_id: str) -> None:
        """Borra el estado del hilo en el checkpointer (al borrar un hilo o un proyecto)."""
        checkpointer = self.graph.checkpointer
        if isinstance(checkpointer, BaseCheckpointSaver):
            await checkpointer.adelete_thread(thread_id)

    async def thread_workspace(self, thread_id: str) -> str | None:
        snapshot = await self.graph.aget_state(_config(thread_id))
        workspace = snapshot.values.get("workspace_id") if snapshot.values else None
        return str(workspace) if workspace else None

    async def history(self, thread_id: str) -> list[dict[str, Any]]:
        snapshot = await self.graph.aget_state(_config(thread_id))
        out: list[dict[str, Any]] = []
        for message in snapshot.values.get("messages", []):
            if isinstance(message, HumanMessage) and not message.additional_kwargs.get("internal"):
                out.append({"role": "user", "content": message.text})
            elif isinstance(message, AIMessage) and not message.tool_calls and message.text:
                out.append({"role": "assistant", "content": message.text})
            elif isinstance(message, ToolMessage):
                continue
        return out
