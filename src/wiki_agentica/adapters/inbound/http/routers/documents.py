"""Documentos, secciones y búsqueda BM25 directa (§19)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse

from wiki_agentica.adapters.inbound.http.context import HttpContext, get_ctx
from wiki_agentica.adapters.inbound.http.schemas import DocumentOut, SearchHitOut, SectionOut
from wiki_agentica.application.services import NotFoundError
from wiki_agentica.domain.markdown import clean_title

router = APIRouter(tags=["documentos"])
Ctx = Annotated[HttpContext, Depends(get_ctx)]


def _not_found(exc: NotFoundError) -> HTTPException:
    return HTTPException(404, str(exc))


@router.get("/workspaces/{ws}/documents", response_model=list[DocumentOut])
async def list_documents(ws: str, ctx: Ctx) -> list[DocumentOut]:
    indexed = {d.doc_id: d for d in ctx.wiki.indexed_documents(ws)}
    out = []
    for doc in ctx.wiki.documents(ws):
        item = indexed.get(doc.doc_id)
        out.append(
            DocumentOut(
                doc_id=doc.doc_id,
                workspace_id=doc.workspace_id,
                title=clean_title(doc.title),
                current_version=doc.current_version,
                publication_status=doc.publication_status.value,
                source_format=item.source_format.value if item else None,
                verification=item.verification.value if item else None,
                published_at=item.published_at if item else None,
                chunk_count=item.chunk_count if item else None,
            )
        )
    return out


@router.get("/documents/{doc_id}")
async def get_document(doc_id: str, ctx: Ctx) -> dict[str, Any]:
    try:
        return ctx.wiki.document_metadata(doc_id)
    except NotFoundError as exc:
        raise _not_found(exc) from exc


@router.get("/documents/{doc_id}/markdown", response_class=PlainTextResponse)
async def get_markdown(doc_id: str, ctx: Ctx) -> str:
    try:
        return ctx.wiki.document_markdown(doc_id)
    except NotFoundError as exc:
        raise _not_found(exc) from exc


@router.get("/documents/{doc_id}/source")
async def get_source(doc_id: str, ctx: Ctx) -> FileResponse:
    """Original intacto. Para PDF, el visor del navegador admite ``#page=N``."""
    try:
        path, mime, name = ctx.wiki.document_source(doc_id)
    except NotFoundError as exc:
        raise _not_found(exc) from exc
    return FileResponse(path, media_type=mime, filename=name, content_disposition_type="inline")


@router.get("/documents/{doc_id}/sections/{section_id}", response_model=SectionOut)
async def get_section(doc_id: str, section_id: str, ctx: Ctx) -> SectionOut:
    try:
        return SectionOut.of(ctx.wiki.section(doc_id, section_id))
    except NotFoundError as exc:
        raise _not_found(exc) from exc


@router.get("/workspaces/{ws}/search", response_model=list[SearchHitOut])
async def search(
    ws: str,
    ctx: Ctx,
    q: Annotated[str, Query(min_length=1, max_length=500)],
    k: Annotated[int, Query(ge=1, le=50)] = 8,
    mode: Literal["or", "and"] = "or",
) -> list[SearchHitOut]:
    return [SearchHitOut.of(hit) for hit in ctx.wiki.search(ws, q, k, mode)]
