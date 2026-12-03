"""Cableado de la búsqueda híbrida (ADR-031): semántica + BM25 solo en el camino de consulta."""

from __future__ import annotations

from pathlib import Path

from tests.fakes.external import FakeEmbedder, FakeReranker
from wiki_agentica.application.ports import Embedder, Reranker
from wiki_agentica.application.use_cases.hybrid import HybridSearchIndex
from wiki_agentica.application.use_cases.rerank import RerankingSearchIndex
from wiki_agentica.bootstrap.container import Container
from wiki_agentica.bootstrap.settings import Settings


class _Container(Container):
    def embedder(self) -> Embedder | None:
        return FakeEmbedder() if self.settings.search_mode == "hybrid" else None

    def reranker(self) -> Reranker | None:
        return FakeReranker() if self.settings.rerank != "none" else None


async def test_hybrid_under_rerank_on_the_query_path_only(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "data", search_mode="hybrid", rerank="onnx")
    async with _Container(settings).wiki_app() as wiki:
        assert isinstance(wiki.query_index, RerankingSearchIndex)
        assert isinstance(wiki.query_index.inner, HybridSearchIndex)
        assert not isinstance(wiki.deps.index, HybridSearchIndex)  # ingesta y relaciones
        assert wiki.deps.index.embedder is not None  # pero la ingesta guarda los vectores
        assert wiki.deps.index.window_chars == 600
        assert wiki.retrieval_config["embed_window_chars"] == 600
        assert wiki.retrieval_config["search_mode"] == "hybrid"
        assert wiki.retrieval_config["hybrid_weights"] == [1.0, 1.0]


async def test_hybrid_without_rerank(tmp_path: Path) -> None:
    async with _Container(
        Settings(data_dir=tmp_path / "data", search_mode="hybrid")
    ).wiki_app() as w:
        assert isinstance(w.query_index, HybridSearchIndex)


async def test_bm25_by_default(tmp_path: Path) -> None:
    async with _Container(Settings(data_dir=tmp_path / "data")).wiki_app() as wiki:
        assert wiki.query_index is wiki.deps.index
        assert wiki.deps.index.embedder is None
        assert wiki.retrieval_config["search_mode"] == "bm25"
        assert "embed_model" not in wiki.retrieval_config
