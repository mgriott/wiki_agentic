"""Casos de uso de consulta que exponen las herramientas del agente, REST y (futuro) MCP.

Todas las funciones reciben el ``workspace_id`` del hilo: el LLM nunca elige el workspace.
Devuelven estructuras JSON-serializables pensadas para el modelo (compactas y con procedencia).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from wiki_agentica.application import telemetry
from wiki_agentica.application.ports import (
    CorpusStore,
    MetadataStore,
    RelationStore,
    Reranker,
    SearchIndex,
    SearchQuery,
    SummaryHit,
    SummaryIndex,
)
from wiki_agentica.domain.errors import InvalidIdentifierError
from wiki_agentica.domain.identifiers import ChunkRef, format_chunk_id, parse_chunk_id
from wiki_agentica.domain.models import Chunk, Locator, SearchHit
from wiki_agentica.domain.states import Classification, SourceFormat
from wiki_agentica.domain.summaries import short_id


def locator_dict(locator: Locator) -> dict[str, Any]:
    return {"kind": locator.kind.value, **locator.to_dict()}


_FORMAT_ALIASES = {"markdown": "md", "jpg": "jpeg", "tif": "tiff", "text": "txt"}


@dataclass(frozen=True, slots=True)
class SearchFilters:
    """Filtros por documento de ``search_knowledge``, ya validados."""

    formats: tuple[SourceFormat, ...] = ()
    classifications: tuple[Classification, ...] = ()
    published_after: datetime | None = None
    published_before: datetime | None = None

    @classmethod
    def parse(
        cls,
        formats: list[str] | None = None,
        classifications: list[str] | None = None,
        published_after: str | None = None,
        published_before: str | None = None,
    ) -> SearchFilters:
        """Valores de texto (herramientas, MCP, CLI) → filtros. ``ValueError`` si no son válidos."""
        try:
            fmts = tuple(
                SourceFormat(_FORMAT_ALIASES.get(f.lower(), f.lower())) for f in formats or ()
            )
        except ValueError as exc:
            allowed = ", ".join(f.value for f in SourceFormat if f is not SourceFormat.LEGACY_OLE)
            raise ValueError(f"formato desconocido ({exc}); use: {allowed}") from exc
        try:
            classes = tuple(Classification(c.lower()) for c in classifications or ())
        except ValueError as exc:
            allowed = ", ".join(c.value for c in Classification)
            raise ValueError(f"clasificación desconocida ({exc}); use: {allowed}") from exc
        return cls(fmts, classes, _parse_date(published_after), _parse_date(published_before))

    def describe(self) -> dict[str, Any]:
        """Forma compacta para la telemetría (solo los filtros activos)."""
        out: dict[str, Any] = {}
        if self.formats:
            out["formats"] = [f.value for f in self.formats]
        if self.classifications:
            out["classifications"] = [c.value for c in self.classifications]
        if self.published_after:
            out["published_after"] = self.published_after.isoformat()
        if self.published_before:
            out["published_before"] = self.published_before.isoformat()
        return out


def _parse_date(value: str | None) -> datetime | None:
    """ISO 8601 (``2026-10-01`` o con hora); sin zona horaria se asume UTC."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"fecha no válida {value!r}: use AAAA-MM-DD") from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def hit_dict(hit: SearchHit) -> dict[str, Any]:
    source = {"source": hit.original_name} if hit.original_name else {}
    return {
        "chunk_id": hit.chunk_id,
        "doc_id": hit.doc_id,
        "section_id": hit.section_id,
        "title": hit.title,
        **source,
        "heading_path": list(hit.heading_path),
        "snippet": hit.snippet,
        "score": round(hit.score, 3),
        "locator": locator_dict(hit.locator),
        "verification": hit.verification.value,
    }


GENERATED_NOTE = (
    "RESUMEN GENERADO por un modelo: orienta, NO se cita. Para afirmar algo, lee con read_passage "
    "los fragmentos indicados y cita esos fragmentos."
)


def summary_dict(hit: SummaryHit) -> dict[str, Any]:
    """Resumen para el modelo: las citas cortas [cNNNN] pasan a chunk_id completos."""
    full = {short_id(c): c for c in hit.cited}
    text = re.sub(r"\[(c\d{4,})\]", lambda m: f"[{full.get(m.group(1), m.group(1))}]", hit.text)
    return {
        "generated": True,
        "note": GENERATED_NOTE,
        "doc_id": hit.doc_id,
        "title": hit.title,
        "level": hit.level,
        "heading_path": list(hit.heading_path),
        "summary": text,
        "read_to_cite": list(hit.cited),
    }


@dataclass(frozen=True, slots=True)
class QueryService:
    index: SearchIndex
    relations: RelationStore
    metadata: MetadataStore
    corpus: CorpusStore
    summaries: SummaryIndex | None = None  # capa de resúmenes generados (ADR-030)
    reranker: Reranker | None = None  # reordena los resúmenes candidatos (ADR-028)

    def search_summaries(
        self, workspace_id: str, query: str, top_k: int = 1
    ) -> list[dict[str, Any]]:
        """Resúmenes generados más pertinentes para la pregunta (vacío si no hay capa)."""
        if self.summaries is None:
            return []
        with telemetry.span(
            "retrieval.search",
            component="retrieval.summaries",
            workspace_id=workspace_id,
            tool="search_summaries",
            strategy="bm25-fts5" + ("+rerank" if self.reranker else ""),
            query_ref=telemetry.ref(query),
        ) as span:
            pool = self.summaries.search_summaries(
                SearchQuery(workspace_id, query, top_k=10 if self.reranker else top_k)
            )
            if self.reranker is not None and len(pool) > 1:
                try:
                    scores = self.reranker.score(query, [f"{h.title}\n{h.text}" for h in pool])
                    order = sorted(range(len(pool)), key=lambda i: (-scores[i], i))
                    pool = [pool[i] for i in order]
                except Exception as exc:  # sin rerank, el orden BM25 sigue sirviendo
                    span.set(rerank_error=type(exc).__name__)
            hits = pool[:top_k]
            span.set(returned=len(hits), results=[f"{h.doc_id}#{h.group_id}" for h in hits])
        return [summary_dict(h) for h in hits]

    def orientation(self, workspace_id: str, query: str) -> list[dict[str, Any]]:
        """Paquete de orientación para la búsqueda previa (ADR-030): la ficha del DOCUMENTO más
        pertinente (su tesis) y, si es otra, la del PASAJE más pertinente (el detalle). Una pregunta
        amplia necesita la tesis; una puntual, el pasaje: se entregan ambas y el modelo elige."""
        found = self.search_summaries(workspace_id, query, top_k=3)
        if not found:
            return []
        best = found[0]
        items = (
            self.summaries.document_summaries(workspace_id, best["doc_id"])
            if self.summaries
            else []
        )
        doc_level = next((summary_dict(h) for h in items if h.level == "document"), None)
        passage = next((f for f in found if f["level"] != "document"), None)
        pack = [s for s in (doc_level, passage) if s is not None]
        return pack or [best]

    def get_overview(self, workspace_id: str, doc_id: str) -> dict[str, Any]:
        """Resumen generado del documento y de sus pasajes, con los fragmentos que citan."""
        items = self.summaries.document_summaries(workspace_id, doc_id) if self.summaries else []
        if not items:
            return {"error": f"{doc_id} todavía no tiene resúmenes generados"}
        document = [summary_dict(i) for i in items if i.level == "document"]
        return {
            "doc_id": doc_id,
            "title": items[0].title,
            "generated": True,
            "note": GENERATED_NOTE,
            "document": document[0]["summary"] if document else None,
            "passages": [
                {
                    "heading_path": list(i.heading_path),
                    "summary": summary_dict(i)["summary"],
                    "read_to_cite": list(i.cited),
                }
                for i in items
                if i.level != "document"
            ],
        }

    def search_knowledge(
        self,
        workspace_id: str,
        query: str,
        top_k: int = 8,
        doc_ids: list[str] | None = None,
        mode: Literal["or", "and"] = "or",
        filters: SearchFilters | None = None,
    ) -> list[dict[str, Any]]:
        top_k = max(1, min(top_k, 20))
        filters = filters or SearchFilters()
        with telemetry.span(
            "retrieval.search",
            component="retrieval.fts5",
            workspace_id=workspace_id,
            tool="search_knowledge",
            strategy="bm25-fts5",
            params={
                "top_k": top_k,
                "mode": mode,
                "doc_ids": list(doc_ids or ()),
                **filters.describe(),
            },
            query_ref=telemetry.ref(query),
        ) as span:
            hits = self.index.search(
                SearchQuery(
                    workspace_id,
                    query,
                    top_k,
                    mode,
                    tuple(doc_ids or ()),
                    formats=filters.formats,
                    classifications=filters.classifications,
                    published_after=filters.published_after,
                    published_before=filters.published_before,
                )
            )
            span.set(
                returned=len(hits),
                results=[
                    {
                        "chunk_id": h.chunk_id,
                        "doc_id": h.doc_id,
                        "score": round(h.score, 4),
                        "rank": rank,
                    }
                    for rank, h in enumerate(hits, 1)
                ],
            )
            span.attach(query=query)
        telemetry.stats()["queries"].append(telemetry.ref(query))
        return [hit_dict(h) for h in hits]

    def get_section(self, workspace_id: str, doc_id: str, section_id: str) -> dict[str, Any]:
        with telemetry.span(
            "retrieval.read", component="retrieval.read", tool="get_section", doc_id=doc_id
        ) as span:
            section = self.index.get_section(workspace_id, doc_id, section_id)
            if section is None:
                span.set(status="functional_error", error_code="TOOL_NOT_FOUND")
                return {"error": f"No existe la sección {section_id} en {doc_id}"}
            chunks = self.index.get_chunks(workspace_id, section.chunk_ids)
            span.set(
                section_id=section_id,
                chunk_ids=[c.chunk_id for c in chunks],
                chars=sum(len(c.content) for c in chunks),
            )
        return {
            "doc_id": doc_id,
            "section_id": section_id,
            "heading_path": list(section.heading_path),
            "locator": locator_dict(section.locator),
            "chunks": [self._chunk(c) for c in chunks],
        }

    def read_passage(
        self, workspace_id: str, chunk_id: str, before: int = 1, after: int = 1
    ) -> dict[str, Any]:
        """Texto íntegro de un fragmento y sus vecinos (misma versión del documento)."""
        try:
            ref = parse_chunk_id(chunk_id)
        except InvalidIdentifierError:
            return {"error": f"chunk_id inválido: {chunk_id}"}
        before, after = max(0, min(before, 3)), max(0, min(after, 3))
        with telemetry.span(
            "retrieval.read", component="retrieval.read", tool="read_passage", doc_id=ref.doc_id
        ) as span:
            result = self._read_passage(workspace_id, chunk_id, ref, before, after)
            chunks = result.get("chunks", [])
            span.set(
                chunk_ids=[c["chunk_id"] for c in chunks],
                chars=sum(len(c["content"]) for c in chunks),
                status="ok" if chunks else "functional_error",
            )
        return result

    def _read_passage(
        self, workspace_id: str, chunk_id: str, ref: ChunkRef, before: int, after: int
    ) -> dict[str, Any]:
        ids = [
            format_chunk_id(ref.doc_id, ref.version, n)
            for n in range(max(0, ref.ordinal - before), ref.ordinal + after + 1)
        ]
        chunks = self.index.get_chunks(workspace_id, ids)
        if not any(c.chunk_id == chunk_id for c in chunks):
            return {"error": f"No existe el fragmento {chunk_id} en este workspace"}
        return {
            "doc_id": ref.doc_id,
            "chunks": [
                {**self._chunk(c), "section_id": c.section_id, "heading_path": list(c.heading_path)}
                for c in chunks
            ],
        }

    def section_chunks(self, workspace_id: str, doc_id: str, section_id: str) -> list[Chunk]:
        section = self.index.get_section(workspace_id, doc_id, section_id)
        return self.index.get_chunks(workspace_id, section.chunk_ids) if section else []

    @staticmethod
    def _chunk(chunk: Chunk) -> dict[str, Any]:
        return {
            "chunk_id": chunk.chunk_id,
            "content": chunk.content,
            "locator": locator_dict(chunk.locator),
        }

    def get_document(self, workspace_id: str, doc_id: str, max_chars: int = 1500) -> dict[str, Any]:
        meta = self.metadata.read(workspace_id, doc_id)
        if meta is None or meta.get("publication", {}).get("status") != "published":
            return {"error": f"{doc_id} no está publicado en este workspace"}
        markdown = self.corpus.read_body(meta["content"]["file"])
        outline = self.index.document_outline(workspace_id, doc_id)
        return {
            "doc_id": doc_id,
            "title": meta["title"],
            "format": meta["source"]["format"],
            "original_name": meta["source"]["original_name"],
            "pages": meta["source"].get("pages"),
            "language": meta["content"]["language"],
            "verification": meta["publication"]["verification"],
            "outline": [{"section_id": s, "heading_path": list(h)} for s, h in outline],
            "beginning": markdown[: max(200, min(max_chars, 4000))],
            **self._document_summary(workspace_id, doc_id),
        }

    def _document_summary(self, workspace_id: str, doc_id: str) -> dict[str, Any]:
        items = self.summaries.document_summaries(workspace_id, doc_id) if self.summaries else []
        document = [summary_dict(i) for i in items if i.level == "document"]
        if not document:
            return {}
        return {"summary": document[0]["summary"], "summary_note": GENERATED_NOTE}

    def get_related(self, workspace_id: str, doc_id: str) -> list[dict[str, Any]]:
        titles = {d.doc_id: d.title for d in self.index.list_documents(workspace_id)}
        relations = [
            *self.relations.related(workspace_id, doc_id),
            *self.relations.backlinks(workspace_id, doc_id),
        ]
        return [
            {
                "doc_id": r.dst_doc,
                "title": titles.get(r.dst_doc, "?"),
                "kind": r.kind,
                "evidence": r.evidence,
            }
            for r in relations
            if r.dst_doc in titles
        ]

    def list_documents(self, workspace_id: str) -> list[dict[str, Any]]:
        return [
            {
                "doc_id": d.doc_id,
                "title": d.title,
                "format": d.source_format.value,
                "published_at": d.published_at.isoformat(),
                "verification": d.verification.value,
                "chunks": d.chunk_count,
            }
            for d in self.index.list_documents(workspace_id)
        ]
