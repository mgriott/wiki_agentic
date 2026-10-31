"""Ingesta: subida, trabajos, revisión, reintento y SSE de progreso (§19)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse, PlainTextResponse
from sse_starlette.sse import EventSourceResponse

from wiki_agentica.adapters.inbound.http.context import HttpContext, get_ctx
from wiki_agentica.adapters.inbound.http.schemas import (
    EventOut,
    JobAccepted,
    JobDetail,
    JobOut,
    ReviewIn,
)
from wiki_agentica.application.services import (
    FileTooLargeError,
    NotFoundError,
    UnsupportedFormatError,
)
from wiki_agentica.domain.errors import DomainError
from wiki_agentica.domain.states import ReviewDecision

router = APIRouter(tags=["ingesta"])
Ctx = Annotated[HttpContext, Depends(get_ctx)]


@router.post(
    "/workspaces/{ws}/documents",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobAccepted,
)
async def upload_document(
    ws: str,
    ctx: Ctx,
    file: Annotated[UploadFile, File(description="Documento a ingerir")],
    replaces_doc_id: Annotated[str | None, Form()] = None,
    expect_sha256: Annotated[str | None, Form()] = None,
    classification: Annotated[
        str | None, Form(description="public | internal | confidential | restricted")
    ] = None,
) -> JobAccepted:
    worker = ctx.worker(ws)
    limit = ctx.wiki.deps.config.format_policy.max_size_bytes
    data = await file.read(limit + 1)
    try:
        job = await ctx.wiki.submit(
            ws,
            file.filename or "archivo",
            data,
            expect_sha256=expect_sha256 or None,
            replaces_doc_id=replaces_doc_id or None,
            classification=classification or None,
        )
    except FileTooLargeError as exc:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, str(exc)) from exc
    except UnsupportedFormatError as exc:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc)) from exc
    except DomainError as exc:  # p. ej. clasificación no válida
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    worker.notify()
    return JobAccepted(
        job_id=job.job_id,
        state=job.state.value,
        events_url=f"/api/v1/jobs/{job.job_id}/events",
    )


@router.get("/workspaces/{ws}/jobs", response_model=list[JobOut])
async def list_jobs(ws: str, ctx: Ctx, limit: int = 50) -> list[JobOut]:
    return [JobOut.of(job) for job in ctx.wiki.jobs(ws, limit)]


def _job_or_404(ctx: HttpContext, job_id: str) -> JobOut:
    try:
        return JobOut.of(ctx.wiki.job(job_id))
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/jobs/{job_id}", response_model=JobDetail)
async def get_job(job_id: str, ctx: Ctx) -> JobDetail:
    job = _job_or_404(ctx, job_id)
    return JobDetail(
        **job.model_dump(),
        events=[EventOut.of(e) for e in ctx.wiki.events(job_id)],
        validation_report=ctx.wiki.validation_report(job_id),
    )


@router.get("/jobs/{job_id}/events")
async def job_events(job_id: str, ctx: Ctx) -> EventSourceResponse:
    """SSE: primero el historial, luego los eventos en vivo hasta un estado terminal o pausa."""
    _job_or_404(ctx, job_id)
    bus = ctx.wiki.deps.events
    live = bus.subscribe(job_id)

    async def stream() -> AsyncIterator[dict[str, str]]:
        history = ctx.wiki.events(job_id)
        seen = {(e.ts, e.state, e.message) for e in history}
        for event in history:
            yield {"event": "job", "data": EventOut.of(event).model_dump_json()}
        current = ctx.wiki.job(job_id).state
        if current.is_terminal or current.is_paused:
            yield {"event": "end", "data": json.dumps({"state": current.value})}
            return
        async for event in live:
            if (event.ts, event.state, event.message) in seen:
                continue
            yield {"event": "job", "data": EventOut.of(event).model_dump_json()}
        final = ctx.wiki.job(job_id).state
        yield {"event": "end", "data": json.dumps({"state": final.value})}

    return EventSourceResponse(stream(), ping=15)


@router.get("/jobs/{job_id}/markdown", response_class=PlainTextResponse)
async def job_markdown(job_id: str, ctx: Ctx) -> str:
    """Markdown canónico de un trabajo aún no publicado (panel de revisión)."""
    try:
        return ctx.wiki.review_material(job_id)[0]
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/jobs/{job_id}/source")
async def job_source(job_id: str, ctx: Ctx) -> FileResponse:
    try:
        _, path, name = ctx.wiki.review_material(job_id)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    detected = ctx.wiki.deps.detector.detect(path, name_hint=name)
    mime = detected.mime if detected else "application/octet-stream"
    return FileResponse(path, media_type=mime, filename=name, content_disposition_type="inline")


@router.post("/jobs/{job_id}/review", response_model=JobOut)
async def review_job(job_id: str, body: ReviewIn, ctx: Ctx) -> JobOut:
    job = _job_or_404(ctx, job_id)
    try:
        await ctx.worker(job.workspace_id).review(
            job_id, ReviewDecision(body.decision), body.reviewer, body.notes
        )
    except DomainError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return _job_or_404(ctx, job_id)


@router.post("/jobs/{job_id}/retry", response_model=JobOut)
async def retry_job(job_id: str, ctx: Ctx) -> JobOut:
    job = _job_or_404(ctx, job_id)
    try:
        await ctx.worker(job.workspace_id).retry(job_id)
    except DomainError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return _job_or_404(ctx, job_id)
