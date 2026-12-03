"""Búsqueda híbrida (F2-E8, ADR-031): fusión RRF y respaldo a BM25."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.fakes.external import FakeEmbedder
from wiki_agentica.adapters.outbound.sqlite.connection import Database
from wiki_agentica.adapters.outbound.sqlite.fts_index import MIGRATIONS, Fts5SearchIndex
from wiki_agentica.application.ports import SearchIndex
from wiki_agentica.application.ports.search import IndexedDocument, SearchQuery
from wiki_agentica.application.use_cases.hybrid import HybridSearchIndex, rrf_fuse
from wiki_agentica.domain.models import Chunk, Locator
from wiki_agentica.domain.states import LocatorKind, SourceFormat, Verification

NOW = datetime(2026, 10, 15, tzinfo=UTC)
WS = "default"


def test_rrf_rewards_agreement_and_respects_weights() -> None:
    fused = rrf_fuse([["a", "b", "c"], ["b", "d", "e"]], [1.0, 1.0], k=60)
    assert [key for key, _ in fused][:2] == ["b", "a"]  # b está en las dos listas
    heavy = rrf_fuse([["a", "b"], ["b", "a"]], [2.0, 1.0], k=60)
    assert heavy[0][0] == "a"  # la primera lista pesa el doble


def test_rrf_ties_keep_the_first_list_order_and_handles_empty() -> None:
    assert [k for k, _ in rrf_fuse([["x"], ["y"]], [1.0, 1.0])] == ["x", "y"]
    assert rrf_fuse([[], []], [1.0, 1.0]) == []
    with pytest.raises(ValueError):
        rrf_fuse([["a"]], [1.0, 1.0])


def _chunk(doc_id: str, n: int, text: str) -> Chunk:
    return Chunk(
        doc_id,
        1,
        n,
        "s0001",
        ("Informe",),
        text,
        0,
        len(text),
        Locator(LocatorKind.SECTION),
        "a" * 64,
    )


def _index(*, fail: bool = False) -> tuple[Fts5SearchIndex, FakeEmbedder]:
    embedder = FakeEmbedder(synonyms={"ganancia": "margen", "utilidad": "margen"}, fail=fail)
    idx = Fts5SearchIndex(Database(":memory:", MIGRATIONS), embedder=embedder)
    texts = [
        "El margen operativo fue del 18 por ciento.",  # solo la semántica lo ve con 'ganancia'
        "La ganancia aparece escrita literalmente en este otro texto sobre ventas.",  # BM25
        "Las rutas de transporte cambiaron en marzo.",
    ]
    idx.publish(
        IndexedDocument(
            "DOC-000001", WS, "Informe", 1, SourceFormat.PDF, Verification.VERIFIED, NOW, 3
        ),
        [_chunk("DOC-000001", n, t) for n, t in enumerate(texts)],
    )
    embedder.calls = 0
    return idx, embedder


def _hybrid(idx: Fts5SearchIndex, embedder: FakeEmbedder) -> HybridSearchIndex:
    return HybridSearchIndex(idx, idx, embedder, candidates=10)


def test_is_a_search_index() -> None:
    idx, embedder = _index()
    assert isinstance(_hybrid(idx, embedder), SearchIndex)


def test_semantic_hit_joins_the_lexical_one() -> None:
    idx, embedder = _index()
    query = SearchQuery(WS, "ganancia", top_k=3)
    bm25 = [h.chunk_id for h in idx.search(query)]
    assert len(bm25) == 1  # BM25 solo ve el texto que dice "ganancia" literalmente
    hybrid = _hybrid(idx, embedder).search(query)
    ids = [h.chunk_id for h in hybrid]
    assert bm25[0] in ids and len(ids) > 1  # la semántica trae más candidatos
    assert hybrid[0].score >= hybrid[-1].score
    assert all(h.snippet for h in hybrid)  # también los que solo vienen de la semántica


def test_shared_hits_keep_the_highlighted_bm25_snippet() -> None:
    idx, embedder = _index()
    hits = _hybrid(idx, embedder).search(SearchQuery(WS, "ganancia", top_k=3))
    literal = next(h for h in hits if "literalmente" in h.snippet)
    assert "[ganancia]" in literal.snippet


def test_top_k_and_filters_are_respected() -> None:
    idx, embedder = _index()
    hybrid = _hybrid(idx, embedder)
    assert len(hybrid.search(SearchQuery(WS, "ganancia", top_k=1))) == 1
    assert hybrid.search(SearchQuery(WS, "ganancia", doc_ids=("DOC-999999",))) == []


def test_embedder_failure_falls_back_to_bm25() -> None:
    idx, _ = _index()
    broken = FakeEmbedder(fail=True, name=idx.embedder.name)  # type: ignore[union-attr]
    query = SearchQuery(WS, "ganancia", top_k=3)
    assert _hybrid(idx, broken).search(query) == idx.search(query)


def test_no_vectors_falls_back_to_bm25(tmp_path: Path) -> None:
    plain = Fts5SearchIndex(Database(tmp_path / "p.sqlite", MIGRATIONS))
    plain.publish(
        IndexedDocument("DOC-000001", WS, "I", 1, SourceFormat.PDF, Verification.VERIFIED, NOW, 1),
        [_chunk("DOC-000001", 0, "El margen operativo fue alto.")],
    )
    hybrid = HybridSearchIndex(plain, plain, FakeEmbedder())
    query = SearchQuery(WS, "margen")
    assert hybrid.search(query) == plain.search(query)
