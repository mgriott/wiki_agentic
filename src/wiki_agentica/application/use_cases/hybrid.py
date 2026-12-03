"""Búsqueda híbrida (F2-E8, ADR-031): semántica primero, BM25 como complemento y fusión RRF.

``HybridSearchIndex`` decora un ``SearchIndex`` solo en el camino de consulta, por debajo del
rerank: ``semántica + BM25 → RRF → cross-encoder``. La ingesta y las relaciones usan el índice
sin decorar. Si el embedder falla o no hay vectores, se devuelve el orden BM25: la búsqueda nunca
se cae.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from wiki_agentica.application import telemetry
from wiki_agentica.application.ports.search import (
    Embedder,
    IndexedDocument,
    SearchIndex,
    SearchQuery,
    VectorSearch,
)
from wiki_agentica.domain.models import Chunk, SearchHit, Section

RRF_K = 60


def rrf_fuse(
    rankings: Sequence[Sequence[str]], weights: Sequence[float], k: int = RRF_K
) -> list[tuple[str, float]]:
    """Fusión por rango recíproco: ``Σ peso / (k + posición)``. Mayor puntaje primero; a igual
    puntaje gana quien aparece antes en la primera lista donde aparece (orden estable)."""
    if len(rankings) != len(weights):
        raise ValueError("un peso por lista")
    scores: dict[str, float] = {}
    first_seen: dict[str, tuple[int, int]] = {}
    for list_no, (ranking, weight) in enumerate(zip(rankings, weights, strict=True)):
        for position, key in enumerate(ranking, start=1):
            scores[key] = scores.get(key, 0.0) + weight / (k + position)
            first_seen.setdefault(key, (list_no, position))
    return sorted(scores.items(), key=lambda item: (-item[1], first_seen[item[0]]))


class HybridSearchIndex:
    """Implementa ``SearchIndex``: delega en ``inner`` y fusiona en ``search`` los resultados
    semánticos (``vectors``) con los léxicos (``inner``)."""

    def __init__(
        self,
        inner: SearchIndex,
        vectors: VectorSearch,
        embedder: Embedder,
        *,
        candidates: int = 20,
        weights: tuple[float, float] = (1.0, 1.0),  # (semántica, BM25)
        rrf_k: int = RRF_K,
    ) -> None:
        self.inner = inner
        self.vectors = vectors
        self.embedder = embedder
        self.candidates = candidates
        self.weights = weights
        self.rrf_k = rrf_k

    def search(self, query: SearchQuery) -> list[SearchHit]:
        pool = max(query.top_k, self.candidates)
        pool_query = replace(query, top_k=pool)
        lexical = self.inner.search(pool_query)
        with telemetry.span(
            "retrieval.hybrid",
            component="retrieval.hybrid",
            model=self.embedder.name,
            weights=list(self.weights),
        ) as span:
            try:
                (vector,) = self.embedder.embed_queries([query.text])
                semantic = self.vectors.search_vectors(pool_query, vector)
            except Exception as exc:  # degradar al orden BM25, nunca cortar la búsqueda
                span.fail(exc)
                span.set(fallback="bm25")
                return lexical[: query.top_k]
            if not semantic:
                span.set(fallback="bm25", reason="sin vectores")
                return lexical[: query.top_k]
            by_id = {h.chunk_id: h for h in semantic}
            by_id |= {h.chunk_id: h for h in lexical}  # BM25 gana: trae el fragmento resaltado
            fused = rrf_fuse(
                [[h.chunk_id for h in semantic], [h.chunk_id for h in lexical]],
                self.weights,
                self.rrf_k,
            )
            span.set(
                semantic=len(semantic),
                lexical=len(lexical),
                both=len({h.chunk_id for h in semantic} & {h.chunk_id for h in lexical}),
            )
        return [replace(by_id[key], score=round(score, 6)) for key, score in fused][: query.top_k]

    # -------------------------------------------------------------- delegación

    def publish(self, document: IndexedDocument, chunks: Sequence[Chunk]) -> None:
        self.inner.publish(document, chunks)

    def remove(self, workspace_id: str, doc_id: str) -> None:
        self.inner.remove(workspace_id, doc_id)

    def get_chunks(self, workspace_id: str, chunk_ids: Sequence[str]) -> list[Chunk]:
        return self.inner.get_chunks(workspace_id, chunk_ids)

    def get_section(self, workspace_id: str, doc_id: str, section_id: str) -> Section | None:
        return self.inner.get_section(workspace_id, doc_id, section_id)

    def list_documents(self, workspace_id: str) -> list[IndexedDocument]:
        return self.inner.list_documents(workspace_id)

    def count_documents(self, workspace_id: str) -> int:
        return self.inner.count_documents(workspace_id)

    def document_outline(self, workspace_id: str, doc_id: str) -> list[tuple[str, tuple[str, ...]]]:
        return self.inner.document_outline(workspace_id, doc_id)
