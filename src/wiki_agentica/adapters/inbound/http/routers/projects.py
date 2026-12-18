"""Proyectos con chat, hilos y notas (ADR-038/039); políticas y guardarraíles (ADR-040)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sse_starlette.sse import EventSourceResponse

from wiki_agentica.adapters.inbound.http.context import HttpContext, get_ctx
from wiki_agentica.adapters.inbound.http.routers.chat import ChatIn, sse_events
from wiki_agentica.adapters.inbound.http.schemas import (
    FixedRuleOut,
    GuardrailsIO,
    NoteIn,
    NoteOut,
    PolicyIn,
    PolicyOut,
    PolicyPatch,
    ProjectIn,
    ProjectOut,
    ProjectPatch,
    ThreadDetailOut,
    ThreadOut,
    ThreadPatch,
    TurnOut,
)
from wiki_agentica.application.projects import ProjectService
from wiki_agentica.domain.errors import NotFoundError, ProjectValidationError
from wiki_agentica.domain.projects import (
    FIXED_RULES,
    Policy,
    PolicyScope,
    Project,
    ProjectNote,
    ThreadInfo,
    ThreadTurn,
)

router = APIRouter(tags=["proyectos"])
Ctx = Annotated[HttpContext, Depends(get_ctx)]


def _service(ctx: HttpContext) -> ProjectService:
    if ctx.wiki.projects is None:
        raise HTTPException(503, "Proyectos no disponibles")
    return ctx.wiki.projects


def _workspace(ctx: HttpContext, ws: str) -> ProjectService:
    if not ctx.wiki.workspace_exists(ws):
        raise HTTPException(404, f"No existe el workspace {ws!r}")
    return _service(ctx)


def _project_out(p: Project) -> ProjectOut:
    return ProjectOut(
        id=p.id,
        workspace_id=p.workspace_id,
        name=p.name,
        topic=p.topic,
        context=p.context,
        doc_ids=list(p.doc_ids),
        created_at=p.created_at,
        updated_at=p.updated_at,
    )


def _thread_out(t: ThreadInfo) -> ThreadOut:
    return ThreadOut(
        thread_id=t.thread_id,
        project_id=t.project_id,
        title=t.title,
        created_at=t.created_at,
        updated_at=t.updated_at,
    )


def _turn_out(t: ThreadTurn) -> TurnOut:
    return TurnOut(
        seq=t.seq,
        question=t.question,
        answer=t.answer,
        citations=list(t.citations),
        warnings=list(t.warnings),
        evidence_insufficient=t.evidence_insufficient,
        created_at=t.created_at,
    )


def _note_out(n: ProjectNote) -> NoteOut:
    return NoteOut(
        id=n.id,
        project_id=n.project_id,
        text=n.text,
        source_thread=n.source_thread,
        created_at=n.created_at,
    )


def _policy_out(p: Policy) -> PolicyOut:
    return PolicyOut(
        id=p.id,
        scope=p.scope.value,
        project_id=p.project_id,
        title=p.title,
        text=p.text,
        enabled=p.enabled,
        created_at=p.created_at,
    )


def _project(service: ProjectService, ws: str, project_id: str) -> Project:
    try:
        return service.get_project(project_id, ws)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


# ------------------------------------------------------------------ proyectos


@router.get("/workspaces/{ws}/projects", response_model=list[ProjectOut])
async def list_projects(ws: str, ctx: Ctx) -> list[ProjectOut]:
    return [_project_out(p) for p in _workspace(ctx, ws).list_projects(ws)]


@router.post("/workspaces/{ws}/projects", response_model=ProjectOut, status_code=201)
async def create_project(ws: str, body: ProjectIn, ctx: Ctx) -> ProjectOut:
    service = _workspace(ctx, ws)
    try:
        project = service.create_project(ws, body.name, body.topic, body.context, body.doc_ids)
    except ProjectValidationError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _project_out(project)


@router.get("/workspaces/{ws}/projects/{project_id}", response_model=ProjectOut)
async def get_project(ws: str, project_id: str, ctx: Ctx) -> ProjectOut:
    return _project_out(_project(_workspace(ctx, ws), ws, project_id))


@router.patch("/workspaces/{ws}/projects/{project_id}", response_model=ProjectOut)
async def update_project(ws: str, project_id: str, body: ProjectPatch, ctx: Ctx) -> ProjectOut:
    service = _workspace(ctx, ws)
    _project(service, ws, project_id)
    try:
        project = service.update_project(project_id, **body.model_dump(exclude_none=True))
    except ProjectValidationError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _project_out(project)


@router.delete("/workspaces/{ws}/projects/{project_id}", status_code=204)
async def delete_project(ws: str, project_id: str, ctx: Ctx) -> Response:
    service = _workspace(ctx, ws)
    _project(service, ws, project_id)
    for thread_id in service.delete_project(project_id):
        await ctx.wiki.chat.delete_thread_state(thread_id)
    return Response(status_code=204)


# ------------------------------------------------------------------ chat e hilos


@router.post("/workspaces/{ws}/projects/{project_id}/chat")
async def project_chat(
    ws: str, project_id: str, body: ChatIn, ctx: Ctx, request: Request
) -> EventSourceResponse:
    service = _workspace(ctx, ws)
    _project(service, ws, project_id)
    thread_id = body.thread_id or ctx.wiki.ids.new_thread_id()
    if service.thread_belongs_elsewhere(project_id, thread_id):
        raise HTTPException(409, "La conversación pertenece a otro proyecto")
    known = service.store.get_thread(thread_id) is not None
    if not known and await ctx.wiki.chat.thread_workspace(thread_id) is not None:
        raise HTTPException(409, "La conversación no pertenece a este proyecto")
    request_id = getattr(request.state, "request_id", None)
    return EventSourceResponse(
        sse_events(ctx, ws, thread_id, body.message, body.debug, project_id, request_id), ping=15
    )


@router.get("/workspaces/{ws}/projects/{project_id}/threads", response_model=list[ThreadOut])
async def list_threads(ws: str, project_id: str, ctx: Ctx) -> list[ThreadOut]:
    service = _workspace(ctx, ws)
    _project(service, ws, project_id)
    return [_thread_out(t) for t in service.list_threads(project_id)]


@router.get(
    "/workspaces/{ws}/projects/{project_id}/threads/{thread_id}", response_model=ThreadDetailOut
)
async def get_thread(ws: str, project_id: str, thread_id: str, ctx: Ctx) -> ThreadDetailOut:
    service = _workspace(ctx, ws)
    _project(service, ws, project_id)
    try:
        info = service.get_thread(project_id, thread_id)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    return ThreadDetailOut(
        thread=_thread_out(info), turns=[_turn_out(t) for t in service.turns(project_id, thread_id)]
    )


@router.patch(
    "/workspaces/{ws}/projects/{project_id}/threads/{thread_id}", response_model=ThreadOut
)
async def rename_thread(
    ws: str, project_id: str, thread_id: str, body: ThreadPatch, ctx: Ctx
) -> ThreadOut:
    service = _workspace(ctx, ws)
    _project(service, ws, project_id)
    try:
        return _thread_out(service.rename_thread(project_id, thread_id, body.title))
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ProjectValidationError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.delete("/workspaces/{ws}/projects/{project_id}/threads/{thread_id}", status_code=204)
async def delete_thread(ws: str, project_id: str, thread_id: str, ctx: Ctx) -> Response:
    service = _workspace(ctx, ws)
    _project(service, ws, project_id)
    try:
        service.delete_thread(project_id, thread_id)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    await ctx.wiki.chat.delete_thread_state(thread_id)
    return Response(status_code=204)


# ------------------------------------------------------------------ notas


@router.get("/workspaces/{ws}/projects/{project_id}/notes", response_model=list[NoteOut])
async def list_notes(ws: str, project_id: str, ctx: Ctx) -> list[NoteOut]:
    service = _workspace(ctx, ws)
    _project(service, ws, project_id)
    return [_note_out(n) for n in service.list_notes(project_id)]


@router.post(
    "/workspaces/{ws}/projects/{project_id}/notes", response_model=NoteOut, status_code=201
)
async def add_note(ws: str, project_id: str, body: NoteIn, ctx: Ctx) -> NoteOut:
    service = _workspace(ctx, ws)
    _project(service, ws, project_id)
    try:
        return _note_out(service.add_note(project_id, body.text, body.source_thread))
    except ProjectValidationError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.delete("/workspaces/{ws}/projects/{project_id}/notes/{note_id}", status_code=204)
async def delete_note(ws: str, project_id: str, note_id: str, ctx: Ctx) -> Response:
    service = _workspace(ctx, ws)
    _project(service, ws, project_id)
    try:
        service.delete_note(project_id, note_id)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    return Response(status_code=204)


# ------------------------------------------------------------------ políticas y guardarraíles


@router.get("/policies/fixed", response_model=list[FixedRuleOut])
async def fixed_rules() -> list[FixedRuleOut]:
    return [
        FixedRuleOut(id=r.id, title=r.title, description=r.description, enforcement=r.enforcement)
        for r in FIXED_RULES
    ]


@router.get("/policies", response_model=list[PolicyOut])
async def list_policies(
    ctx: Ctx, scope: PolicyScope = PolicyScope.GLOBAL, project_id: str | None = None
) -> list[PolicyOut]:
    try:
        return [_policy_out(p) for p in _service(ctx).list_policies(scope, project_id)]
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ProjectValidationError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/policies", response_model=PolicyOut, status_code=201)
async def add_policy(body: PolicyIn, ctx: Ctx) -> PolicyOut:
    try:
        policy = _service(ctx).add_policy(
            PolicyScope(body.scope), body.title, body.text, body.project_id, body.enabled
        )
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ProjectValidationError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _policy_out(policy)


@router.patch("/policies/{policy_id}", response_model=PolicyOut)
async def update_policy(policy_id: str, body: PolicyPatch, ctx: Ctx) -> PolicyOut:
    try:
        policy = _service(ctx).update_policy(policy_id, **body.model_dump(exclude_none=True))
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ProjectValidationError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _policy_out(policy)


@router.delete("/policies/{policy_id}", status_code=204)
async def delete_policy(policy_id: str, ctx: Ctx) -> Response:
    try:
        _service(ctx).delete_policy(policy_id)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    return Response(status_code=204)


@router.get("/settings/guardrails", response_model=GuardrailsIO)
async def get_guardrails(ctx: Ctx) -> GuardrailsIO:
    return GuardrailsIO(strict_citations=_service(ctx).strict_citations())


@router.put("/settings/guardrails", response_model=GuardrailsIO)
async def put_guardrails(body: GuardrailsIO, ctx: Ctx) -> GuardrailsIO:
    service = _service(ctx)
    service.set_strict_citations(body.strict_citations)
    return GuardrailsIO(strict_citations=service.strict_citations())
