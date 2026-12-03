"""Índice de búsqueda (BM25 en el MVP; vectores/híbrido detrás del mismo puerto, ADR-006)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable

from wiki_agentica.domain.models import Chunk, Relation, SearchHit, Section
from wiki_agentica.domain.states import (
    DEFAULT_CLASSIFICATION,
    Classification,
    SourceFormat,
    Verification,
)


@dataclass(frozen=True, slots=True)
class IndexedDocument:
    doc_id: str
    workspace_id: str
    title: str
    version: int
    source_format: SourceFormat
    verification: Verification
    published_at: datetime
    chunk_count: int
    classification: Classification = DEFAULT_CLASSIFICATION  # ADR-027
    original_name: str = ""


@dataclass(frozen=True, slots=True)
class SearchQuery:
    workspace_id: str  # siempre obligatorio: el chat nunca sale de su workspace
    text: str
    top_k: int = 8
    mode: Literal["or", "and"] = "or"
    doc_ids: tuple[str, ...] = ()
    # Filtros por documento (vacío / None = sin filtro); no cambian el ranking de lo que pasa
    formats: tuple[SourceFormat, ...] = ()
    classifications: tuple[Classification, ...] = ()
    published_after: datetime | None = None
    published_before: datetime | None = None


@runtime_checkable
class SearchIndex(Protocol):
    def publish(self, document: IndexedDocument, chunks: Sequence[Chunk]) -> None:
        """Reemplaza atómicamente los fragmentos previos del documento (ADR-012)."""
        ...

    def remove(self, workspace_id: str, doc_id: str) -> None: ...

    def search(self, query: SearchQuery) -> list[SearchHit]: ...

    def get_chunks(self, workspace_id: str, chunk_ids: Sequence[str]) -> list[Chunk]: ...

    def get_section(self, workspace_id: str, doc_id: str, section_id: str) -> Section | None: ...

    def list_documents(self, workspace_id: str) -> list[IndexedDocument]: ...

    def count_documents(self, workspace_id: str) -> int: ...

    def document_outline(self, workspace_id: str, doc_id: str) -> list[tuple[str, tuple[str, ...]]]:
        """``(section_id, heading_path)`` de cada sección indexada, en orden."""
        ...


@dataclass(frozen=True, slots=True)
class SummaryHit:
    """Resumen generado (ADR-030): orienta, no se cita. ``cited`` son fragmentos reales."""

    doc_id: str
    title: str
    level: str  # "document" | "passage"
    group_id: str
    heading_path: tuple[str, ...]
    text: str
    cited: tuple[str, ...]
    score: float


@runtime_checkable
class SummaryIndex(Protocol):
    """Capa de resúmenes generados, separada de los fragmentos (ADR-030)."""

    def publish_summaries(
        self, workspace_id: str, doc_id: str, version: int, summaries: Sequence[SummaryHit]
    ) -> None:
        """Reemplaza atómicamente los resúmenes del documento."""
        ...

    def remove_summaries(self, workspace_id: str, doc_id: str) -> None: ...

    def search_summaries(self, query: SearchQuery) -> list[SummaryHit]: ...

    def document_summaries(self, workspace_id: str, doc_id: str) -> list[SummaryHit]:
        """Resumen del documento primero y luego los pasajes en orden."""
        ...


@runtime_checkable
class Reranker(Protocol):
    """Reordena candidatos de la búsqueda léxica (F2-E10, ADR-028)."""

    name: str  # modelo, para la telemetría y las corridas de evaluación

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        """Un puntaje por pasaje (mayor = más relevante), en el mismo orden."""
        ...


@runtime_checkable
class Embedder(Protocol):
    """Vectoriza texto para la búsqueda semántica (F2-E8, ADR-031). Vectores normalizados (L2)."""

    name: str  # modelo, para la telemetría y para saber qué vectores hay que recalcular
    dim: int

    def embed_queries(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_passages(self, texts: Sequence[str]) -> list[list[float]]: ...


@runtime_checkable
class VectorSearch(Protocol):
    """Búsqueda por similitud sobre los vectores guardados junto a los fragmentos."""

    def search_vectors(self, query: SearchQuery, vector: Sequence[float]) -> list[SearchHit]:
        """Los ``query.top_k`` fragmentos más cercanos (``score`` = coseno), con los mismos
        filtros que ``SearchIndex.search``. Sin vectores guardados devuelve ``[]``."""
        ...

    def missing_vectors(self, workspace_id: str) -> int:
        """Fragmentos publicados sin vector del modelo actual (``wiki reindex`` los completa)."""
        ...


@runtime_checkable
class RelationStore(Protocol):
    def replace_for(
        self, workspace_id: str, src_doc: str, relations: Sequence[Relation]
    ) -> None: ...

    def related(self, workspace_id: str, doc_id: str) -> list[Relation]: ...

    def backlinks(self, workspace_id: str, doc_id: str) -> list[Relation]: ...

    def orphans(self, workspace_id: str) -> list[str]: ...
