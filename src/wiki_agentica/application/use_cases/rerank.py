"""Rerank de la búsqueda (F2-E10, ADR-028): BM25 propone candidatos y un cross-encoder los reordena.

``RerankingSearchIndex`` decora un ``SearchIndex`` solo en el camino de consulta (chat, MCP,
``wiki search``, ``wiki eval``). La ingesta y las relaciones léxicas usan el índice sin decorar.
Si el reranker falla, se devuelve el orden BM25: la búsqueda nunca se cae por el rerank.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from wiki_agentica.application import telemetry
from wiki_agentica.application.ports.search import (
    IndexedDocument,
    Reranker,
    SearchIndex,
    SearchQuery,
)
from wiki_agentica.domain.models import Chunk, SearchHit, Section
from wiki_agentica.domain.query import TermExpander, query_terms
from wiki_agentica.domain.windows import focus_window


def passage_text(
    hit: SearchHit,
    chunk: Chunk | None,
    terms: Sequence[str] = (),
    window_chars: int = 0,
) -> str:
    """Lo que ve el cross-encoder: título, ruta de encabezados y el texto del fragmento.

    Con ``window_chars > 0`` el cuerpo es la ventana del fragmento que más se parece a la consulta
    (``focus_window``), no su inicio: el modelo trunca a ~256 tokens y la mayoría de los fragmentos
    es más larga. El fragmento que se cita y se entrega al LLM no cambia."""
    heading = " > ".join(hit.heading_path)
    body = chunk.content if chunk is not None else hit.snippet
    if window_chars > 0:
        body = focus_window(body, terms, window_chars)
    return "\n".join(part for part in (hit.title, heading, body) if part)


class RerankingSearchIndex:
    """Implementa ``SearchIndex``: delega en ``inner`` y reordena los resultados de ``search``."""

    def __init__(
        self,
        inner: SearchIndex,
        reranker: Reranker,
        candidates: int = 20,
        *,
        window_chars: int = 0,
        expand: TermExpander | None = None,
    ) -> None:
        self.inner = inner
        self.reranker = reranker
        self.candidates = candidates
        self.window_chars = window_chars  # 0 = fragmento entero (se trunca en el modelo)
        self.expand = expand

    def search(self, query: SearchQuery) -> list[SearchHit]:
        """Reordena los ``candidates`` primeros de BM25; si se piden más, el resto sigue en
        orden BM25 detrás (así ``wiki eval`` mide Recall@20 con cualquier número de candidatos)."""
        found = self.inner.search(replace(query, top_k=max(query.top_k, self.candidates)))
        pool, tail = found[: self.candidates], found[self.candidates :]
        if len(pool) < 2:
            return found[: query.top_k]
        with telemetry.span(
            "retrieval.rerank",
            component="retrieval.rerank",
            model=self.reranker.name,
            candidates=len(pool),
        ) as span:
            try:
                chunks = {
                    c.chunk_id: c
                    for c in self.inner.get_chunks(query.workspace_id, [h.chunk_id for h in pool])
                }
                terms = query_terms(query.text, self.expand) if self.window_chars > 0 else ()
                passages = [
                    passage_text(h, chunks.get(h.chunk_id), terms, self.window_chars) for h in pool
                ]
                scores = self.reranker.score(query.text, passages)
                if len(scores) != len(pool):
                    raise ValueError(f"{len(scores)} puntajes para {len(pool)} candidatos")
            except Exception as exc:  # degradar al orden BM25, nunca cortar la búsqueda
                span.fail(exc)
                span.set(fallback="bm25")
                return found[: query.top_k]
            # orden estable: a igual puntaje se conserva el orden BM25
            order = sorted(range(len(pool)), key=lambda i: (-scores[i], i))
            span.set(bm25_positions=[i + 1 for i in order[: query.top_k]])  # 1 = primero en BM25
        reranked = [replace(pool[i], score=round(float(scores[i]), 6)) for i in order]
        return (reranked + tail)[: query.top_k]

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
