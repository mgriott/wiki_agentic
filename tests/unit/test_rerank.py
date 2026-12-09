"""Rerank de candidatos BM25 (F2-E10, ADR-028) con un reranker falso."""

from __future__ import annotations

from datetime import UTC, datetime

from tests.fakes.external import FakeReranker
from tests.fakes.stores import InMemorySearchIndex
from wiki_agentica.application.ports import Reranker, SearchIndex
from wiki_agentica.application.ports.search import IndexedDocument, SearchQuery
from wiki_agentica.application.use_cases.rerank import RerankingSearchIndex
from wiki_agentica.domain.models import Chunk, Locator
from wiki_agentica.domain.states import LocatorKind, SourceFormat, Verification

NOW = datetime(2026, 10, 15, tzinfo=UTC)
WS = "default"


def _index() -> InMemorySearchIndex:
    index = InMemorySearchIndex()
    texts = {
        "DOC-000001": [
            "informe informe informe con muchas repeticiones de informe",  # gana en BM25 falso
            "el margen operativo del informe fue del 18 por ciento",
            "informe de rutas",
        ],
        "DOC-000002": ["informe sobre margen operativo regional", "otro informe"],
    }
    for doc_id, contents in texts.items():
        chunks = [
            Chunk(
                doc_id,
                1,
                n,
                "s0001",
                ("Informe",),
                c,
                0,
                len(c),
                Locator(LocatorKind.SECTION),
                "a" * 64,
            )
            for n, c in enumerate(contents)
        ]
        fmt = SourceFormat.PDF if doc_id == "DOC-000001" else SourceFormat.MARKDOWN
        index.publish(
            IndexedDocument(doc_id, WS, doc_id, 1, fmt, Verification.VERIFIED, NOW, len(chunks)),
            chunks,
        )
    return index


def test_is_a_search_index_and_fake_is_a_reranker() -> None:
    assert isinstance(RerankingSearchIndex(_index(), FakeReranker()), SearchIndex)
    assert isinstance(FakeReranker(), Reranker)


def test_reorders_candidates_and_cuts_to_top_k() -> None:
    inner = _index()
    bm25 = [h.chunk_id for h in inner.search(SearchQuery(WS, "informe margen operativo", top_k=5))]
    assert bm25[0] == "DOC-000001@v1#c0000"
    reranker = FakeReranker()
    hits = RerankingSearchIndex(inner, reranker, candidates=20).search(
        SearchQuery(WS, "informe margen operativo", top_k=2)
    )
    assert [h.chunk_id for h in hits] == ["DOC-000001@v1#c0001", "DOC-000002@v1#c0000"]
    assert hits[0].score == 3.0  # el puntaje pasa a ser el del reranker
    # se puntuaron todos los candidatos (no solo top_k) con el texto íntegro
    query, passages = reranker.calls[0]
    assert query == "informe margen operativo" and len(passages) == 5
    assert any("18 por ciento" in p for p in passages)


def test_ties_keep_bm25_order_and_filters_apply() -> None:
    inner = _index()
    reranker = RerankingSearchIndex(inner, FakeReranker(), candidates=20)
    # palabras de ≤ 3 letras: el reranker falso da 0 a todos → empate total
    query = SearchQuery(WS, "de", top_k=8)
    bm25 = [h.chunk_id for h in inner.search(query)]
    assert len(bm25) >= 3
    assert [h.chunk_id for h in reranker.search(query)] == bm25
    only_md = reranker.search(
        SearchQuery(WS, "informe margen operativo", formats=(SourceFormat.MARKDOWN,))
    )
    assert {h.doc_id for h in only_md} == {"DOC-000002"}


def test_failure_falls_back_to_bm25() -> None:
    inner = _index()
    query = SearchQuery(WS, "informe margen operativo", top_k=3)
    hits = RerankingSearchIndex(inner, FakeReranker(fail=True)).search(query)
    assert [h.chunk_id for h in hits] == [h.chunk_id for h in inner.search(query)]


def test_other_methods_delegate() -> None:
    inner = _index()
    wrapped = RerankingSearchIndex(inner, FakeReranker())
    assert wrapped.count_documents(WS) == 2
    assert wrapped.get_section(WS, "DOC-000001", "s0001") == inner.get_section(
        WS, "DOC-000001", "s0001"
    )
    assert wrapped.document_outline(WS, "DOC-000002") == inner.document_outline(WS, "DOC-000002")


def test_only_the_first_candidates_are_reranked_rest_keeps_bm25_order() -> None:
    inner = _index()
    query = SearchQuery(WS, "informe margen operativo", top_k=5)
    bm25 = [h.chunk_id for h in inner.search(query)]
    reranker = FakeReranker()
    hits = RerankingSearchIndex(inner, reranker, candidates=2).search(query)
    assert len(reranker.calls[0][1]) == 2  # solo 2 pasajes puntuados
    assert sorted(h.chunk_id for h in hits[:2]) == sorted(bm25[:2])
    assert [h.chunk_id for h in hits[2:]] == bm25[2:]


def test_passage_text_shows_the_window_that_answers_the_question() -> None:
    from wiki_agentica.application.use_cases.rerank import passage_text
    from wiki_agentica.domain.models import SearchHit

    filler = " ".join(f"Frase de relleno número {n} sin interés." for n in range(30))
    content = f"{filler} La trompeta llama a la fiesta de las bodas. {filler}"
    chunk = Chunk(
        "DOC-000001", 1, 0, "s0001", ("Sermón",), content, 0, len(content),
        Locator(LocatorKind.SECTION), "a" * 64,
    )  # fmt: skip
    hit = SearchHit(
        "DOC-000001@v1#c0000", "DOC-000001", "El Rapto", ("Sermón",), "…", 1.0,
        Locator(LocatorKind.SECTION), Verification.VERIFIED,
    )  # fmt: skip
    full = passage_text(hit, chunk)
    assert full.endswith(content)
    focused = passage_text(hit, chunk, ["trompet", "fiesta"], 400)
    assert focused.startswith("El Rapto\nSermón\n")
    assert "La trompeta llama a la fiesta" in focused
    assert len(focused) < len(full) / 2
