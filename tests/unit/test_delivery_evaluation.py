"""``wiki eval --delivery`` (ADR-030): mide la evidencia citable que entrega la búsqueda previa."""

from __future__ import annotations

from dataclasses import replace

from tests.fakes.stores import InMemorySummaryIndex
from tests.graphs.test_chat_graph import C1, query  # noqa: F401 — fixture
from wiki_agentica.application.chat.query import QueryService
from wiki_agentica.application.ports import SummaryHit
from wiki_agentica.application.use_cases.delivery_evaluation import evaluate_delivery
from wiki_agentica.application.use_cases.evaluation import GoldResolver, parse_dataset

DATASET = [
    {
        "id": "x1",
        "question": "facturación",
        "type": "single_fact",
        "evidence": [{"doc_id": "DOC-000001", "quote": "La facturación alcanzó 1250 millones"}],
    },
    {
        "id": "x2",
        "question": "¿de qué trata el informe? rentabilidad",
        "type": "document_topic",
        "evidence": [{"doc_id": "DOC-000001", "quote": "El margen operativo fue del 18"}],
    },
    {"id": "x3", "question": "¿Quién fundó Rapture?", "type": "unanswerable"},
]


def _run(service: QueryService) -> dict[str, object]:
    report = evaluate_delivery(
        service, GoldResolver(service.index, "default"), "default", parse_dataset(DATASET), reads=1
    )
    assert report.skipped == ("x3",)
    return {i.id: i for i in report.items} | {"summary": report.summary()}


def test_without_summaries(query: QueryService) -> None:  # noqa: F811
    result = _run(query)
    assert result["x1"].gold_delivered  # type: ignore[attr-defined]
    assert result["x2"].summary_doc is None  # type: ignore[attr-defined]


def test_summary_adds_the_most_cited_chunk(query: QueryService) -> None:  # noqa: F811
    layer = InMemorySummaryIndex()
    layer.publish_summaries(
        "default",
        "DOC-000001",
        1,
        [
            SummaryHit(
                "DOC-000001",
                "Informe anual",
                "document",
                "doc",
                (),
                "rentabilidad [c0001]",
                (C1,),
                0.0,
            )
        ],
    )
    result = _run(replace(query, summaries=layer))
    x2 = result["x2"]
    assert x2.gold_delivered and C1 in x2.delivered  # type: ignore[attr-defined]
    assert x2.summary_on_target is True  # type: ignore[attr-defined]
    assert result["summary"]["summary_rate"] > 0  # type: ignore[index]
