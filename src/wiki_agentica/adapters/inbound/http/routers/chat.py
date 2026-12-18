"""Chat agéntico por SSE (§19): ``node``, ``tool_call``, ``tool_result``, ``token``, ``final``."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from wiki_agentica.adapters.inbound.http.context import HttpContext, get_ctx
from wiki_agentica.application import telemetry

router = APIRouter(tags=["chat"])
Ctx = Annotated[HttpContext, Depends(get_ctx)]


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    thread_id: str | None = Field(default=None, max_length=64)
    debug: bool = False  # emite eventos debug_* con el contexto que ve el LLM


@router.post("/workspaces/{ws}/chat")
async def chat(ws: str, body: ChatIn, ctx: Ctx, request: Request) -> EventSourceResponse:
    if not ctx.wiki.workspace_exists(ws):
        raise HTTPException(404, f"No existe el workspace {ws!r}")
    thread_id = body.thread_id or ctx.wiki.ids.new_thread_id()
    owner = await ctx.wiki.chat.thread_workspace(thread_id)
    if owner is not None and owner != ws:
        raise HTTPException(409, "La conversación pertenece a otro workspace")

    request_id = getattr(request.state, "request_id", None)
    return EventSourceResponse(
        sse_events(ctx, ws, thread_id, body.message, body.debug, None, request_id), ping=15
    )


async def sse_events(
    ctx: HttpContext,
    ws: str,
    thread_id: str,
    message: str,
    debug: bool,
    project_id: str | None,
    request_id: str | None,
) -> AsyncIterator[dict[str, str]]:
    """Flujo SSE de un turno de chat (con o sin proyecto): ``thread``, eventos y ``final``."""
    yield {"event": "thread", "data": json.dumps({"thread_id": thread_id})}
    try:
        with telemetry.bind(request_id=request_id):  # el cuerpo SSE corre tras el middleware
            async for event in ctx.wiki.chat.stream(ws, thread_id, message, debug, project_id):
                kind = str(event.get("type", "message"))
                payload = {k: v for k, v in event.items() if k != "type"}
                data = json.dumps(payload, ensure_ascii=False, default=str)
                yield {"event": kind, "data": data}
    except Exception as exc:  # el cliente recibe el error como evento, no un corte mudo
        yield {"event": "error", "data": json.dumps({"message": str(exc)}, ensure_ascii=False)}


@router.get("/workspaces/{ws}/chat/{thread_id}")
async def chat_history(ws: str, thread_id: str, ctx: Ctx) -> dict[str, Any]:
    owner = await ctx.wiki.chat.thread_workspace(thread_id)
    if owner is None:
        raise HTTPException(404, "Conversación inexistente")
    if owner != ws:
        raise HTTPException(409, "La conversación pertenece a otro workspace")
    return {"thread_id": thread_id, "messages": await ctx.wiki.chat.history(thread_id)}


@router.get("/runs")
async def recent_runs(ctx: Ctx, limit: int = 20) -> list[dict[str, Any]]:
    """Ejecuciones recientes del chat (resumen ``chat.answer``, F2-E2)."""
    if ctx.wiki.traces is None:
        raise HTTPException(503, "Telemetría no disponible")
    return ctx.wiki.traces.recent_runs(max(1, min(limit, 200)))


@router.get("/runs/{key}")
async def run_events(key: str, ctx: Ctx) -> dict[str, Any]:
    """Línea de tiempo de una ejecución por run_id, thread_id, job_id o request_id."""
    if ctx.wiki.traces is None:
        raise HTTPException(503, "Telemetría no disponible")
    events = ctx.wiki.traces.events_for(key)
    if not events:
        raise HTTPException(404, f"Sin eventos para {key}")
    return {"key": key, "events": events}
