"""Telemetría del chat (F2-E2): correlación completa y sin efecto funcional."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from tests.fakes.llm import ScriptedChatModel, call
from tests.graphs.test_chat_graph import C0, C1, query  # noqa: F401 — fixture
from tests.unit.test_telemetry import ListSink, sink  # noqa: F401 — fixture
from wiki_agentica.application.chat.graph import build_chat_graph
from wiki_agentica.application.chat.nodes import ChatDeps
from wiki_agentica.application.chat.query import QueryService
from wiki_agentica.application.chat.service import ChatService


def _script() -> ScriptedChatModel:
    return ScriptedChatModel(
        script=[
            call("search_knowledge", query="facturación"),
            call("read_passage", "c2", chunk_id=C0, after=1),
            AIMessage(f"1250 millones [{C0}] y 18 % [{C1}]."),
        ]
    )


async def test_one_question_is_fully_correlated(query: QueryService, sink: ListSink) -> None:  # noqa: F811
    deps = ChatDeps(query=query, model=_script(), run_info={"provider": "fake", "model": "m"})
    result = await ChatService(build_chat_graph(deps, InMemorySaver())).ask(
        "default", "THR-T", "¿Facturación?"
    )
    run_ids = {e.get("run_id") for e in sink.events}
    assert run_ids == {result["run_id"]}  # todos los eventos de la pregunta, un solo run_id
    assert {e["thread_id"] for e in sink.events} == {"THR-T"}
    kinds = [e["event"] for e in sink.events]
    for expected in (
        "graph.node", "retrieval.search", "retrieval.read", "tool.call", "context.assemble",
        "llm.call", "citation.verify", "chat.answer", "graph.run",
    ):  # fmt: skip
        assert expected in kinds, expected
    nodes = {e["node"] for e in sink.events if e["event"] == "graph.node"}
    assert {"prepare", "agent", "tools", "verify_citations", "finalize"} <= nodes
    assert all("duration_ms" in e for e in sink.events if e["event"] == "graph.node")
    (answer,) = [e for e in sink.events if e["event"] == "chat.answer"]
    assert C0 in answer["chunks"]["retrieved"] and C1 in answer["chunks"]["delivered"]
    assert answer["chunks"]["cited"] == [C0, C1] and answer["model"] == "m"
    assert answer["content"] == {"answer": f"1250 millones [{C0}] y 18 % [{C1}]."}
    search = next(e for e in sink.events if e["event"] == "retrieval.search")
    assert search["results"][0]["chunk_id"] == C0 and "facturación" not in search["query_ref"]
    assert kinds[-1] == "graph.run"


async def test_search_results_identical_with_and_without_instrumentation(
    query: QueryService,  # noqa: F811
    sink: ListSink,  # noqa: F811
) -> None:
    from wiki_agentica.application import telemetry
    from wiki_agentica.application.ports.telemetry import NullTelemetry

    instrumented = query.search_knowledge("default", "facturación margen", top_k=5)
    telemetry.install(NullTelemetry())
    plain = query.search_knowledge("default", "facturación margen", top_k=5)
    assert instrumented == plain and sink.events  # mismo resultado; los eventos sí se emitieron


async def test_old_chat_threads_are_pruned(query: QueryService) -> None:  # noqa: F811
    model = ScriptedChatModel(script=[AIMessage("EVIDENCIA INSUFICIENTE: x")] * 2)
    service = ChatService(build_chat_graph(ChatDeps(query=query, model=model), InMemorySaver()))
    await service.ask("default", "THR-OLD", "¿x?")
    await service.ask("default", "THR-NEW", "¿y?")
    future = datetime.now(UTC) + timedelta(days=1)
    assert await service.prune_threads(["THR-OLD"], future) == 1
    assert await service.thread_workspace("THR-OLD") is None
    assert await service.thread_workspace("THR-NEW") == "default"
    past = datetime.now(UTC) - timedelta(days=1)
    assert await service.prune_threads(["THR-NEW"], past) == 0
