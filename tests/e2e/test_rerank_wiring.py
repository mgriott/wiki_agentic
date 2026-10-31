"""Cableado del rerank (ADR-028): solo el camino de consulta usa el índice decorado."""

from __future__ import annotations

from pathlib import Path

from tests.fakes.external import FakeReranker
from wiki_agentica.application.ports import Reranker
from wiki_agentica.application.use_cases.rerank import RerankingSearchIndex
from wiki_agentica.bootstrap.container import Container
from wiki_agentica.bootstrap.settings import Settings


class _Container(Container):
    def reranker(self) -> Reranker | None:
        return FakeReranker() if self.settings.rerank != "none" else None


async def test_query_path_is_reranked_ingestion_is_not(tmp_path: Path) -> None:
    container = _Container(Settings(data_dir=tmp_path / "data", rerank="onnx"))
    async with container.wiki_app() as wiki:
        assert isinstance(wiki.query_index, RerankingSearchIndex)
        assert wiki.query is not None and wiki.query.index is wiki.query_index
        assert not isinstance(wiki.deps.index, RerankingSearchIndex)  # ingesta y relaciones
        assert wiki.retrieval_config["rerank"] == "onnx"
        assert wiki.retrieval_config["rerank_candidates"] == 10


async def test_disabled_by_default(tmp_path: Path) -> None:
    async with _Container(Settings(data_dir=tmp_path / "data")).wiki_app() as wiki:
        assert wiki.query_index is wiki.deps.index
        assert wiki.retrieval_config["rerank"] == "none"
