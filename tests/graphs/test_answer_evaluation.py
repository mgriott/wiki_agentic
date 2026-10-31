"""Evaluación de respuestas (F2-E5b) con el chat real y un modelo falso guionado."""

from __future__ import annotations

import json

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from tests.fakes.llm import ScriptedChatModel, call
from tests.graphs.test_chat_graph import C0, C1, query  # noqa: F401 — fixture
from wiki_agentica.application.chat.graph import build_chat_graph
from wiki_agentica.application.chat.nodes import ChatDeps
from wiki_agentica.application.chat.query import QueryService
from wiki_agentica.application.chat.service import ChatService
from wiki_agentica.application.use_cases.answer_evaluation import (
    AnswerJudge,
    RunEvidence,
    classify,
    collect_evidence,
    evaluate_answers,
)
from wiki_agentica.application.use_cases.evaluation import GoldResolver, parse_dataset

DATASET = [
    {
        "id": "a1",
        "question": "¿Facturación y margen?",
        "type": "multi_part",
        "answer_points": ["1250 millones", "margen del 18 %"],
        "evidence": [{"doc_id": "DOC-000001", "quote": "alcanzó 1250 millones"}],
    },
    {"id": "u1", "question": "¿Quién fundó Rapture?", "type": "unanswerable"},
]


def _verdicts(*values: str) -> AIMessage:
    points = [{"n": n, "verdict": v} for n, v in enumerate(values, 1)]
    return AIMessage("Evaluación:\n" + json.dumps({"points": points}))


async def test_answer_evaluation_end_to_end(query: QueryService) -> None:  # noqa: F811
    chat_model = ScriptedChatModel(
        script=[
            call("search_knowledge", query="facturación margen"),
            call("read_passage", "c2", chunk_id=C0, after=1),
            AIMessage(f"Se facturaron 1250 millones [{C0}]."),
            call("search_knowledge", "c3", query="fundó Rapture"),
            AIMessage("EVIDENCIA INSUFICIENTE: no hay datos sobre Rapture."),
        ]
    )
    judge = ScriptedChatModel(script=[_verdicts("covered", "missing")])
    chat = ChatService(build_chat_graph(ChatDeps(query=query, model=chat_model), InMemorySaver()))
    report = await evaluate_answers(
        chat,
        GoldResolver(query.index, "default"),
        "default",
        parse_dataset(DATASET),
        AnswerJudge(judge),
    )
    a1, u1 = report.items
    assert a1.gold == (C0,)
    assert a1.retrieved_gold == (C0,) and a1.delivered_gold == (C0,) and a1.cited_gold == (C0,)
    assert a1.coverage == 0.5 and a1.verdicts == ("covered", "missing")
    assert (a1.outcome, a1.failure) == ("partial", "C")  # tenía el texto íntegro y omitió el margen
    assert a1.tool_calls == ("search_knowledge", "read_passage")
    assert (u1.outcome, u1.failure, u1.abstained) == ("ok", None, True)
    summary = report.summary()
    assert summary["failures"] == {"C": 1}
    assert summary["abstention_accuracy"] == 1.0 and summary["false_abstention_rate"] == 0.0
    assert summary["answer_coverage_mean"] == 0.5 and summary["gold_cited_rate"] == 1.0
    assert "1250 millones" in judge.seen[0][0].text  # el juez recibe la respuesta


def _run(**sets: set[str]) -> RunEvidence:
    return RunEvidence(
        frozenset(sets.get("retrieved", set())),
        frozenset(sets.get("delivered", set())),
        frozenset(sets.get("omitted", set())),
        (),
        0,
        0,
    )


@pytest.mark.parametrize(
    ("run", "cited", "abstained", "coverage", "expected"),
    [
        (_run(retrieved={"g"}, delivered={"g"}), {"g"}, False, 1.0, ("ok", None)),
        (_run(retrieved={"g"}, delivered={"g"}), {"g"}, False, None, ("ok", None)),
        (_run(retrieved={"g"}, delivered={"g"}), {"g"}, False, 0.5, ("partial", "C")),
        (_run(retrieved={"g"}, omitted={"g"}), set(), True, None, ("fail", "D")),
        (_run(retrieved={"g"}), set(), False, 0.0, ("fail", "B")),
        (_run(retrieved={"x"}), {"x"}, False, 0.5, ("partial", "A")),
        (_run(), set(), True, None, ("fail", "A")),
    ],
)
def test_classify_answerable(
    run: RunEvidence,
    cited: set[str],
    abstained: bool,
    coverage: float | None,
    expected: tuple[str, str | None],
) -> None:
    (item,) = parse_dataset([DATASET[0]])
    assert classify(item, frozenset({"g"}), run, frozenset(cited), abstained, coverage, False) == (
        expected
    )


def test_classify_provider_failure_and_abstention() -> None:
    answerable, unanswerable = parse_dataset(DATASET)
    run = _run()
    assert classify(answerable, frozenset({"g"}), run, frozenset(), False, None, True) == (
        "fail",
        "E",
    )
    assert classify(unanswerable, frozenset(), run, frozenset(), False, None, False) == (
        "fail",
        "abstention",
    )


def test_collect_evidence_separates_snippets_full_text_and_omitted() -> None:
    section = {"chunks": [{"chunk_id": C0, "content": "x"}], "omitted_chunk_ids": [C1]}
    events = [
        {"type": "debug_llm_input", "est_tokens": 100},
        {
            "type": "debug_tool_result",
            "name": "search_knowledge",
            "content": f'[{{"chunk_id": "{C1}"}}]',
            "dropped_chunk_ids": [],
        },
        {
            "type": "debug_tool_result",
            "name": "get_section",
            "content": json.dumps(section),
            "dropped_chunk_ids": [],
        },
        {
            "type": "debug_tool_result",
            "name": "read_passage",
            "content": "recortado " + C0[:-1],
            "dropped_chunk_ids": [],
        },
    ]
    run = collect_evidence(events)
    assert run.retrieved == {C1}
    assert run.delivered == {C0}
    assert run.omitted == {C1}
    assert run.llm_calls == 1 and run.input_tokens == 100
    assert run.tool_calls == ("search_knowledge", "get_section", "read_passage")


async def test_judge_tolerates_bad_output() -> None:
    judge = AnswerJudge(ScriptedChatModel(script=[AIMessage("no sé")]))
    assert await judge.grade("q", "a", ["p1"]) is None
    judge = AnswerJudge(ScriptedChatModel(script=[_verdicts("covered", "inventado")]))
    assert await judge.grade("q", "a", ["p1", "p2", "p3"]) == ["covered", "missing", "missing"]
