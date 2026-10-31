"""Evaluación de búsqueda (F2-E5a) sobre el índice en memoria."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from tests.fakes.stores import InMemorySearchIndex
from wiki_agentica.application.ports.search import IndexedDocument
from wiki_agentica.application.use_cases.evaluation import (
    DatasetError,
    evaluate_search,
    parse_dataset,
)
from wiki_agentica.domain.models import Chunk, Locator
from wiki_agentica.domain.states import LocatorKind, SourceFormat, Verification

TEXTS = [
    "La facturación consolidada alcanzó 1250 millones durante 2024.",
    "El margen operativo fue del 18 por ciento y la plantilla de 3400 empleados.",
    "Perspectivas: inversión tecnológica de 75 millones.",
]


@pytest.fixture
def index() -> InMemorySearchIndex:
    idx = InMemorySearchIndex()
    chunks = [
        Chunk(
            "DOC-000001",
            1,
            n,
            "s0001",
            ("Informe",),
            t,
            0,
            len(t),
            Locator(LocatorKind.PAGES, pages=(1,)),
            "a" * 64,
        )
        for n, t in enumerate(TEXTS)
    ]
    idx.publish(
        IndexedDocument(
            "DOC-000001",
            "default",
            "Informe",
            1,
            SourceFormat.PDF,
            Verification.VERIFIED,
            datetime(2026, 10, 19, tzinfo=UTC),
            len(chunks),
        ),
        chunks,
    )
    return idx


DATASET = [
    {
        "id": "q1",
        "question": "facturación consolidada 2024",
        "type": "single_fact",
        "evidence": [{"doc_id": "DOC-000001", "quote": "alcanzó  1250 millones"}],
    },
    {
        "id": "q2",
        "question": "presupuesto marketing",
        "type": "single_fact",
        "evidence": [{"doc_id": "DOC-000001", "quote": "inversión tecnológica de 75 millones"}],
    },
    {"id": "q3", "question": "¿Quién fundó Rapture?", "type": "unanswerable"},
    {
        "id": "q4",
        "question": "margen",
        "type": "single_fact",
        "evidence": [{"doc_id": "DOC-000001", "quote": "texto que no está en el corpus"}],
    },
]


def test_search_evaluation_resolves_quotes_and_scores(index: InMemorySearchIndex) -> None:
    report = evaluate_search(index, "default", parse_dataset(DATASET), k=3)
    by_id = {i.id: i for i in report.items}
    assert by_id["q1"].gold_chunks == (("DOC-000001@v1#c0000",),)
    assert by_id["q1"].first_rank == 1 and by_id["q1"].rr == 1.0
    assert by_id["q2"].first_rank is None and by_id["q2"].recall[20] == 0.0
    assert by_id["q4"].unresolved_quotes == ("texto que no está en el corpus",)
    summary = report.summary()
    assert summary["skipped_unanswerable"] == ["q3"]
    assert summary["unresolved"] == ["q4"]
    assert summary["scored"] == 2 and summary["recall@1"] == 0.5 and summary["mrr"] == 0.5


def test_quote_crossing_a_chunk_boundary_matches_by_head_or_tail(
    index: InMemorySearchIndex,
) -> None:
    quote = (
        "el margen operativo fue del 18 por ciento y la plantilla de 3400 empleados. "
        "Perspectivas: inversión tecnológica de 75 millones"
    )
    items = parse_dataset(
        [
            {
                "id": "x",
                "question": "plantilla empleados",
                "type": "multi_section",
                "evidence": [{"doc_id": "DOC-000001", "quote": quote}],
            }
        ]
    )
    (result,) = evaluate_search(index, "default", items).items
    assert result.gold_chunks == (("DOC-000001@v1#c0001", "DOC-000001@v1#c0002"),)


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ([{"id": "a", "question": "q", "type": "raro", "evidence": []}], "tipo desconocido"),
        ([{"id": "a", "question": "q", "type": "single_fact"}], "falta evidencia"),
        ([{"id": "a", "type": "single_fact"}], "ítem inválido"),
        ([{"id": "a", "question": "q", "type": "unanswerable"}] * 2, "ids repetidos"),
    ],
)
def test_invalid_datasets_are_rejected(raw: list[dict[str, object]], message: str) -> None:
    with pytest.raises(DatasetError, match=message):
        parse_dataset(raw)
