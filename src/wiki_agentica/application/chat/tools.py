"""Herramientas del agente (§18.1). Los esquemas se enlazan al LLM; la ejecución la hace el
nodo ``tools`` inyectando el ``workspace_id`` del hilo (nunca lo elige el modelo)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, Field

from wiki_agentica.application.chat.query import QueryService, SearchFilters


class search_knowledge(BaseModel):  # noqa: N801 — el nombre de clase es el nombre de la herramienta
    """Busca en la wiki (BM25). Devuelve fragmentos con chunk_id, título, sección, extracto y
    localizador (página/hoja/diapositiva). Reformula con sinónimos si los resultados son pobres."""

    query: str = Field(description="Términos de búsqueda; frases exactas entre comillas.")
    top_k: int = Field(default=8, ge=1, le=20, description="Número de resultados.")
    doc_ids: list[str] | None = Field(default=None, description="Limitar a estos documentos.")
    mode: Literal["or", "and"] = Field(default="or", description="'and' exige todos los términos.")
    formats: list[str] | None = Field(
        default=None, description="Solo estos formatos de origen: pdf, docx, xlsx, pptx, md…"
    )
    published_after: str | None = Field(
        default=None, description="Solo documentos publicados desde esta fecha (AAAA-MM-DD)."
    )


class read_passage(BaseModel):  # noqa: N801
    """Lee el texto ÍNTEGRO de un fragmento (los resultados de búsqueda solo traen un extracto)
    junto con sus fragmentos vecinos. Úsala antes de afirmar cifras, listas o detalles."""

    chunk_id: str = Field(description="Fragmento, p. ej. DOC-000001@v1#c0044.")
    before: int = Field(default=1, ge=0, le=3, description="Fragmentos anteriores a incluir.")
    after: int = Field(default=1, ge=0, le=3, description="Fragmentos posteriores a incluir.")


class get_section(BaseModel):  # noqa: N801
    """Lee una sección completa (todos sus fragmentos). Las secciones largas se recortan:
    para leer alrededor de un resultado concreto, prefiere read_passage."""

    doc_id: str = Field(description="Documento, p. ej. DOC-000001.")
    section_id: str = Field(
        description="Sección, p. ej. s0003: copiar el section_id de un resultado o del outline."
    )


class get_document(BaseModel):  # noqa: N801
    """Metadatos, esquema de secciones (outline) e inicio del texto de un documento."""

    doc_id: str
    max_chars: int = Field(default=1500, ge=200, le=4000)


class get_related(BaseModel):  # noqa: N801
    """Documentos relacionados: enlaces explícitos, backlinks y similitud léxica (BM25)."""

    doc_id: str


class get_overview(BaseModel):  # noqa: N801
    """Resumen GENERADO de un documento y de sus pasajes, para preguntas amplias ("¿qué es…?",
    "¿de qué trata…?", "resume…"). No se cita: lee con read_passage los fragmentos que indica."""

    doc_id: str


class list_documents(BaseModel):  # noqa: N801
    """Lista los documentos publicados del workspace."""


TOOL_SCHEMAS: list[type[BaseModel]] = [
    search_knowledge,
    read_passage,
    get_section,
    get_document,
    get_related,
    get_overview,
    list_documents,
]


ToolResult = tuple[Any, dict[str, dict[str, Any]]]  # (resultado para el modelo, evidencia nueva)


def make_dispatcher(
    query: QueryService, workspace_id: str
) -> dict[str, Callable[[dict[str, Any]], ToolResult]]:
    """Ejecutores por nombre. Cada uno devuelve el resultado y la evidencia que aporta."""

    def _search(args: dict[str, Any]) -> ToolResult:
        params = search_knowledge.model_validate(args)
        filters = SearchFilters.parse(params.formats, published_after=params.published_after)
        hits = query.search_knowledge(
            workspace_id, params.query, params.top_k, params.doc_ids, params.mode, filters
        )
        evidence = {
            h["chunk_id"]: {**h, "text": h["snippet"], "section_id": None, "full": False}
            for h in hits
        }
        return hits, evidence

    def _passage(args: dict[str, Any]) -> ToolResult:
        params = read_passage.model_validate(args)
        result = query.read_passage(workspace_id, params.chunk_id, params.before, params.after)
        docs = {d["doc_id"]: d for d in query.list_documents(workspace_id)}
        doc = docs.get(result.get("doc_id", ""), {})
        evidence = {
            chunk["chunk_id"]: {
                "chunk_id": chunk["chunk_id"],
                "doc_id": result["doc_id"],
                "title": doc.get("title", "?"),
                "heading_path": chunk["heading_path"],
                "section_id": chunk["section_id"],
                "locator": chunk["locator"],
                "verification": doc.get("verification", "verified"),
                "text": chunk["content"],
                "full": True,
            }
            for chunk in result.get("chunks", [])
        }
        return result, evidence

    def _section(args: dict[str, Any]) -> ToolResult:
        params = get_section.model_validate(args)
        result = query.get_section(workspace_id, params.doc_id, params.section_id)
        evidence = {}
        titles = {d["doc_id"]: d for d in query.list_documents(workspace_id)}
        doc = titles.get(params.doc_id, {})
        for chunk in result.get("chunks", []):
            evidence[chunk["chunk_id"]] = {
                "chunk_id": chunk["chunk_id"],
                "doc_id": params.doc_id,
                "title": doc.get("title", "?"),
                "heading_path": result["heading_path"],
                "section_id": params.section_id,
                "locator": chunk["locator"],
                "verification": doc.get("verification", "verified"),
                "text": chunk["content"],
                "full": True,
            }
        return result, evidence

    def _document(args: dict[str, Any]) -> ToolResult:
        params = get_document.model_validate(args)
        return query.get_document(workspace_id, params.doc_id, params.max_chars), {}

    def _related(args: dict[str, Any]) -> ToolResult:
        params = get_related.model_validate(args)
        return query.get_related(workspace_id, params.doc_id), {}

    def _list(_args: dict[str, Any]) -> ToolResult:
        return query.list_documents(workspace_id), {}

    def _overview(args: dict[str, Any]) -> ToolResult:
        params = get_overview.model_validate(args)
        return query.get_overview(workspace_id, params.doc_id), {}  # orienta: no es evidencia

    def _orientation(args: dict[str, Any]) -> ToolResult:  # solo la búsqueda previa (ADR-030)
        return query.orientation(workspace_id, str(args["query"])), {}

    return {
        "search_knowledge": _search,
        "read_passage": _passage,
        "get_section": _section,
        "get_document": _document,
        "get_related": _related,
        "get_overview": _overview,
        "orientation": _orientation,
        "list_documents": _list,
    }


def to_tool_content(result: Any) -> str:
    return json.dumps(result, ensure_ascii=False)
