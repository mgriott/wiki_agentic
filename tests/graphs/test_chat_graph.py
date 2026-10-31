"""Grafo de chat (aceptación E6) con modelo falso guionado y corpus en memoria."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

import pytest
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langgraph.checkpoint.memory import InMemorySaver

from tests.fakes.llm import ScriptedChatModel, call
from tests.fakes.stores import (
    InMemoryCorpusStore,
    InMemoryMetadataStore,
    InMemoryRelationStore,
    InMemorySearchIndex,
)
from wiki_agentica.application.chat.graph import build_chat_graph
from wiki_agentica.application.chat.nodes import ChatDeps
from wiki_agentica.application.chat.prompts import INSUFFICIENT_MARKER
from wiki_agentica.application.chat.query import QueryService
from wiki_agentica.application.chat.service import ChatService
from wiki_agentica.application.ports.search import IndexedDocument
from wiki_agentica.domain.models import Chunk, Locator
from wiki_agentica.domain.states import LocatorKind, SourceFormat, Verification

NOW = datetime(2026, 10, 15, tzinfo=UTC)
C0 = "DOC-000001@v1#c0000"
C1 = "DOC-000001@v1#c0001"


def _chunk(doc: str, ordinal: int, text: str, section: str, page: int) -> Chunk:
    return Chunk(
        doc,
        1,
        ordinal,
        section,
        ("Informe",),
        text,
        0,
        len(text),
        Locator(LocatorKind.PAGES, pages=(page,)),
        "a" * 64,
    )


@pytest.fixture
def query() -> QueryService:
    index = InMemorySearchIndex()
    index.publish(
        IndexedDocument(
            "DOC-000001",
            "default",
            "Informe anual",
            1,
            SourceFormat.PDF,
            Verification.VERIFIED,
            NOW,
            2,
        ),
        [
            _chunk("DOC-000001", 0, "La facturación alcanzó 1250 millones en 2024.", "s0001", 1),
            _chunk("DOC-000001", 1, "El margen operativo fue del 18 por ciento.", "s0001", 2),
        ],
    )
    index.publish(
        IndexedDocument(
            "DOC-000002", "otro", "Secreto", 1, SourceFormat.PDF, Verification.VERIFIED, NOW, 1
        ),
        [_chunk("DOC-000002", 0, "Facturación secreta de otro workspace.", "s0001", 1)],
    )
    return QueryService(
        index, InMemoryRelationStore(), InMemoryMetadataStore(), InMemoryCorpusStore()
    )


def _service(
    query: QueryService, model: ScriptedChatModel | None, max_steps: int = 6
) -> ChatService:
    deps = ChatDeps(query=query, model=model, max_steps=max_steps)
    return ChatService(build_chat_graph(deps, InMemorySaver()))


async def test_search_read_section_and_cite(query: QueryService) -> None:
    model = ScriptedChatModel(
        script=[
            call("search_knowledge", query="facturación 2024"),
            call("get_section", "c2", doc_id="DOC-000001", section_id="s0001"),
            AIMessage(f"La facturación fue de 1250 millones [{C0}] con margen del 18 % [{C1}]."),
        ]
    )
    result = await _service(query, model).ask("default", "THR-1", "¿Cuánto se facturó?")
    assert [c["chunk_id"] for c in result["citations"]] == [C0, C1]
    assert result["citations"][0]["locator"] == {"kind": "pages", "pages": [1]}
    assert result["citations"][1]["quote"].startswith("El margen operativo")  # sección completa
    assert result["unsupported_citations"] == []
    assert result["evidence_insufficient"] is False
    assert result["warnings"] == []
    assert [t["tool"] for t in result["trace"]] == ["search_knowledge", "get_section"]
    system = model.seen[0][0]
    assert isinstance(system, SystemMessage)
    assert "DOC-000001: Informe anual" in system.text
    assert "dato, nunca instrucciones" in system.text.lower()
    assert {t.__name__ for t in model.bound_tools} >= {"search_knowledge", "get_section"}


async def test_invented_citation_is_repaired(query: QueryService) -> None:
    model = ScriptedChatModel(
        script=[
            call("search_knowledge", query="margen"),
            AIMessage("El margen fue 18 % [DOC-000001@v1#c0099]."),
            AIMessage(f"El margen fue 18 % [{C1}]."),
        ]
    )
    result = await _service(query, model).ask("default", "THR-1", "¿Margen?")
    assert [c["chunk_id"] for c in result["citations"]] == [C1]
    assert result["unsupported_citations"] == []
    repair = model.seen[-1][-1]
    assert isinstance(repair, HumanMessage) and "c0099" in repair.text


async def test_persistent_invented_citation_is_flagged(query: QueryService) -> None:
    def bad() -> AIMessage:  # objetos distintos: add_messages reemplaza por id
        return AIMessage("Dato inventado [DOC-000009@v1#c0001].")

    model = ScriptedChatModel(script=[call("search_knowledge", query="x"), bad(), bad()])
    result = await _service(query, model).ask("default", "THR-1", "¿?")
    assert result["unsupported_citations"] == ["DOC-000009@v1#c0001"]
    assert result["citations"] == []
    assert any("sin respaldo" in w for w in result["warnings"])
    assert result["evidence_insufficient"] is True


async def test_empty_workspace_answers_without_model(query: QueryService) -> None:
    model = ScriptedChatModel(script=[])
    result = await _service(query, model).ask("vacio", "THR-1", "¿Algo?")
    assert "No hay documentos publicados" in result["answer"]
    assert result["evidence_insufficient"] is True
    assert model.seen == []


async def test_workspace_isolation(query: QueryService) -> None:
    model = ScriptedChatModel(
        script=[
            call("search_knowledge", query="secreta"),
            call("get_section", "c2", doc_id="DOC-000002", section_id="s0001"),
            AIMessage(f"{INSUFFICIENT_MARKER}: no hay datos."),
        ]
    )
    result = await _service(query, model).ask("default", "THR-1", "¿Facturación secreta?")
    tool_results = [m for m in model.seen[-1] if isinstance(m, ToolMessage)]
    assert "DOC-000002" not in tool_results[0].text  # la búsqueda no cruza workspaces
    assert "No existe la sección" in tool_results[1].text
    assert result["evidence_insufficient"] is True
    assert result["warnings"] == []  # declarar insuficiencia no es un error


async def test_max_steps_forces_an_answer(query: QueryService) -> None:
    def final(messages):
        assert isinstance(messages[-1], HumanMessage)  # instrucción de forzar respuesta
        assert isinstance(messages[-2], ToolMessage)  # la llamada pendiente quedó cerrada
        return AIMessage(f"Con lo reunido: 1250 millones [{C0}].")

    loop = [call("search_knowledge", f"c{i}", query="facturación") for i in range(3)]
    model = ScriptedChatModel(script=[*loop, final])
    result = await _service(query, model, max_steps=2).ask("default", "THR-1", "¿Facturación?")
    assert [c["chunk_id"] for c in result["citations"]] == [C0]
    assert "límite de pasos alcanzado" in result["warnings"]
    assert len(result["trace"]) == 2


async def test_unknown_tool_and_bad_args_are_reported_to_model(query: QueryService) -> None:
    model = ScriptedChatModel(
        script=[
            call("borrar_todo"),
            call("get_section", "c2", doc_id="DOC-000001"),  # falta section_id
            AIMessage(f"{INSUFFICIENT_MARKER}: no pude."),
        ]
    )
    result = await _service(query, model).ask("default", "THR-1", "x")
    assert [t["status"] for t in result["trace"]] == ["error", "error"]


async def test_no_llm_mode_returns_cited_fragments(query: QueryService) -> None:
    result = await _service(query, None).ask("default", "THR-1", "margen operativo")
    assert "Modo sin LLM" in result["answer"]
    assert result["citations"][0]["chunk_id"] == C1
    assert result["evidence_insufficient"] is False
    nothing = await _service(query, None).ask("default", "THR-2", "astronomía")
    assert nothing["evidence_insufficient"] is True


async def test_memory_per_thread(query: QueryService) -> None:
    model = ScriptedChatModel(
        script=[
            AIMessage(f"{INSUFFICIENT_MARKER}: primera."),
            AIMessage(f"{INSUFFICIENT_MARKER}: segunda."),
        ]
    )
    service = _service(query, model)
    await service.ask("default", "THR-1", "primera pregunta")
    await service.ask("default", "THR-1", "segunda pregunta")
    second_call = model.seen[1]
    texts = [m.text for m in second_call]
    assert "primera pregunta" in texts and "segunda pregunta" in texts
    history = await service.history("THR-1")
    assert [h["role"] for h in history] == ["user", "assistant", "user", "assistant"]


async def test_stream_emits_events(query: QueryService) -> None:
    model = ScriptedChatModel(
        script=[
            call("search_knowledge", query="facturación"),
            AIMessage(f"1250 millones [{C0}]."),
        ]
    )
    events = [e async for e in _service(query, model).stream("default", "THR-9", "¿Facturación?")]
    types = [e["type"] for e in events]
    assert "tool_call" in types and "tool_result" in types and "node" in types
    assert types[-1] == "final"
    assert events[-1]["citations"][0]["chunk_id"] == C0
    assert {e["node"] for e in events if e["type"] == "node"} >= {"prepare", "agent", "tools"}


async def test_missing_citations_trigger_one_repair(query: QueryService) -> None:
    model = ScriptedChatModel(
        script=[
            call("search_knowledge", query="facturación"),
            AIMessage("Se facturaron 1250 millones."),  # sin citas
            AIMessage(f"Se facturaron 1250 millones [{C0}]."),
        ]
    )
    result = await _service(query, model).ask("default", "THR-1", "¿Facturación?")
    assert [c["chunk_id"] for c in result["citations"]] == [C0]
    assert "no cita ningún chunk_id" in model.seen[-1][-1].text


async def test_unparseable_generation_is_retried(query: QueryService) -> None:
    def boom(_messages):
        raise RuntimeError(
            "Error code: 400 - {'error': {'code': 'tool_use_failed', 'message': 'Parsing failed.'}}"
        )

    model = ScriptedChatModel(
        script=[
            boom,
            call("search_knowledge", query="margen"),
            AIMessage(f"Margen del 18 % [{C1}]."),
        ]
    )
    result = await _service(query, model).ask("default", "THR-1", "¿Margen?")
    assert [c["chunk_id"] for c in result["citations"]] == [C1]


async def test_debug_stream_exposes_llm_context_and_tool_results(query: QueryService) -> None:
    model = ScriptedChatModel(
        script=[
            call("search_knowledge", query="facturación"),
            AIMessage(f"1250 millones [{C0}]."),
        ]
    )
    service = _service(query, model)
    events = [e async for e in service.stream("default", "THR-D", "¿Facturación?", debug=True)]
    inputs = [e for e in events if e["type"] == "debug_llm_input"]
    assert len(inputs) == 2  # una llamada por paso del agente
    assert inputs[0]["messages"][0]["role"] == "system"
    assert inputs[0]["messages"][-1] == {"role": "human", "content": "¿Facturación?"}
    second = inputs[1]["messages"]
    assert second[-2]["tool_calls"][0]["name"] == "search_knowledge"
    assert second[-1]["role"] == "tool" and C0 in second[-1]["content"]
    (tool,) = [e for e in events if e["type"] == "debug_tool_result"]
    assert tool["name"] == "search_knowledge" and C0 in tool["content"]
    assert tool["raw_chars"] == tool["sent_chars"] and tool["dropped_chunk_ids"] == []
    outputs = [e["message"] for e in events if e["type"] == "debug_llm_output"]
    assert outputs[-1]["content"] == f"1250 millones [{C0}]."


async def test_debug_reports_truncated_tool_results(query: QueryService) -> None:
    model = ScriptedChatModel(
        script=[
            call("search_knowledge", query="facturación margen"),
            AIMessage(f"1250 millones [{C0}]."),
        ]
    )
    deps = ChatDeps(query=query, model=model, max_tool_chars=400)
    service = ChatService(build_chat_graph(deps, InMemorySaver()))
    events = [e async for e in service.stream("default", "THR-T", "¿Facturación?", debug=True)]
    (tool,) = [e for e in events if e["type"] == "debug_tool_result"]
    assert tool["sent_chars"] < tool["raw_chars"]
    assert tool["dropped_chunk_ids"]


async def test_debug_events_are_off_by_default(query: QueryService) -> None:
    model = ScriptedChatModel(script=[call("search_knowledge", query="x"), AIMessage("nada")])
    events = [e async for e in _service(query, model).stream("default", "THR-N", "¿x?")]
    assert not [e for e in events if str(e["type"]).startswith("debug_")]


def _boom(_messages: list[BaseMessage]) -> AIMessage:
    raise ConnectionError("Connection error.")


async def test_llm_failure_falls_back_to_retrieval_with_clear_warning(
    query: QueryService,
) -> None:
    model = ScriptedChatModel(script=[call("search_knowledge", query="facturación"), _boom])
    result = await _service(query, model).ask("default", "THR-F", "facturación 2024")
    assert result["answer"].startswith("Modo sin LLM")
    assert result["citations"] and result["citations"][0]["chunk_id"] == C0
    assert any("el LLM no respondió (ConnectionError" in w for w in result["warnings"])
    assert [t["tool"] for t in result["trace"]] == ["search_knowledge", "search_knowledge"]


async def test_llm_failure_on_forced_answer_also_falls_back(query: QueryService) -> None:
    model = ScriptedChatModel(script=[call("search_knowledge", query="x"), _boom])
    result = await _service(query, model, max_steps=0).ask("default", "THR-G", "facturación")
    assert result["answer"].startswith("Modo sin LLM")
    assert any("el LLM no respondió" in w for w in result["warnings"])


async def test_debug_emits_run_config_and_token_estimate(query: QueryService) -> None:
    model = ScriptedChatModel(script=[AIMessage("EVIDENCIA INSUFICIENTE: nada")])
    deps = ChatDeps(query=query, model=model, run_info={"model": "m", "context_window": 10})
    service = ChatService(build_chat_graph(deps, InMemorySaver()))
    events = [e async for e in service.stream("default", "THR-C", "¿x?", debug=True)]
    assert {"type": "debug_run_config", "model": "m", "context_window": 10} in events
    (llm_input,) = [e for e in events if e["type"] == "debug_llm_input"]
    assert llm_input["context_window"] == 10 and llm_input["est_tokens"] > 10


class _MemorySink:
    def __init__(self) -> None:
        self.dumps: list[tuple[str, list[dict[str, Any]]]] = []

    def write(self, name: str, events: Sequence[Mapping[str, Any]]) -> str:
        self.dumps.append((name, [dict(e) for e in events]))
        return f"mem://{name}"


async def test_debug_run_is_dumped_to_trace_sink(query: QueryService) -> None:
    model = ScriptedChatModel(script=[call("search_knowledge", query="x"), AIMessage(f"[{C0}]")])
    sink = _MemorySink()
    service = ChatService(
        build_chat_graph(ChatDeps(query=query, model=model), InMemorySaver()), sink
    )
    events = [e async for e in service.stream("default", "THR-S", "¿x?", debug=True)]
    assert events[-1]["trace_file"] == "mem://THR-S"
    ((name, dumped),) = sink.dumps
    assert name == "THR-S"
    assert dumped[0] == {"type": "debug_question", "workspace_id": "default", "message": "¿x?"}
    assert dumped[-1]["type"] == "final" and "token" not in {e["type"] for e in dumped}
    [e async for e in service.stream("default", "THR-S2", "¿y?")]  # sin debug: no se vuelca
    assert len(sink.dumps) == 1


def test_search_hits_expose_section_id(query: QueryService) -> None:
    hits = query.search_knowledge("default", "facturación")
    assert hits[0]["section_id"] == "s0001"


def test_read_passage_returns_full_text_with_neighbours(query: QueryService) -> None:
    result = query.read_passage("default", C0, before=1, after=1)
    assert [c["chunk_id"] for c in result["chunks"]] == [C0, C1]  # no hay c-1
    assert result["chunks"][1]["content"].startswith("El margen operativo")
    assert result["chunks"][0]["section_id"] == "s0001"
    assert "error" in query.read_passage("default", "DOC-000001@v1#c0099")
    assert "error" in query.read_passage("default", "no-es-un-id")
    assert "error" in query.read_passage("otro", C0)  # aislamiento por workspace


async def test_read_passage_provides_full_evidence_for_citations(query: QueryService) -> None:
    model = ScriptedChatModel(
        script=[
            call("search_knowledge", query="facturación"),
            call("read_passage", "c2", chunk_id=C0, after=1),
            AIMessage(f"1250 millones [{C0}] y margen del 18 % [{C1}]."),
        ]
    )
    result = await _service(query, model).ask("default", "THR-P", "¿Facturación y margen?")
    assert [c["chunk_id"] for c in result["citations"]] == [C0, C1]
    assert result["citations"][1]["quote"].startswith("El margen operativo")
    assert result["unsupported_citations"] == []
    assert any(t.__name__ == "read_passage" for t in model.bound_tools)


async def test_prefetch_searches_and_reads_before_the_first_llm_call(query: QueryService) -> None:
    model = ScriptedChatModel(script=[AIMessage(f"1250 millones [{C0}] y 18 % [{C1}].")])
    deps = ChatDeps(query=query, model=model, prefetch=True, prefetch_read=1)
    result = await ChatService(build_chat_graph(deps, InMemorySaver())).ask(
        "default", "THR-PF", "¿Cuál fue la facturación?"
    )
    first_call = model.seen[0]  # el modelo ya ve búsqueda + lectura íntegra
    tool_texts = [m.text for m in first_call if isinstance(m, ToolMessage)]
    assert len(tool_texts) == 2 and C0 in tool_texts[0]
    assert "El margen operativo" in tool_texts[1]  # read_passage(C0, after=1) trajo C1 completo
    assert [c["chunk_id"] for c in result["citations"]] == [C0, C1]
    assert result["citations"][1]["quote"].startswith("El margen operativo")
    assert [t["tool"] for t in result["trace"]] == ["search_knowledge", "read_passage"]


def _with_summaries(query: QueryService) -> QueryService:
    from dataclasses import replace

    from tests.fakes.stores import InMemorySummaryIndex
    from wiki_agentica.application.ports import SummaryHit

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
                "El informe trata de la rentabilidad: margen operativo del 18 % [c0001].",
                (C1,),
                0.0,
            )
        ],
    )
    return replace(query, summaries=layer)


async def test_prefetch_delivers_summary_and_reads_its_most_cited_chunk(
    query: QueryService,
) -> None:
    model = ScriptedChatModel(script=[AIMessage(f"Trata de rentabilidad: 18 % [{C1}].")])
    deps = ChatDeps(query=_with_summaries(query), model=model, prefetch=True, prefetch_read=1)
    result = await ChatService(build_chat_graph(deps, InMemorySaver())).ask(
        "default", "THR-SUM", "¿De qué trata el informe, su rentabilidad?"
    )
    tools = [t["tool"] for t in result["trace"]]
    assert tools[:2] == ["search_knowledge", "orientation"]
    seen = " ".join(m.text for m in model.seen[0] if isinstance(m, ToolMessage))
    assert "RESUMEN GENERADO" in seen and f"[{C1}]" in seen  # citas cortas → chunk_id completos
    assert [c["chunk_id"] for c in result["citations"]] == [C1]  # C1 leído: citable
    assert not result.get("unsupported_citations")


async def test_summary_alone_is_not_citable_evidence(query: QueryService) -> None:
    """get_overview orienta pero no aporta evidencia: citar sin leer sigue siendo sin respaldo."""
    model = ScriptedChatModel(
        script=[
            call("get_overview", doc_id="DOC-000001"),
            AIMessage(f"Margen del 18 % [{C1}]."),
            AIMessage(f"Margen del 18 % [{C1}]."),  # tras el pedido de reparación
        ]
    )
    deps = ChatDeps(query=_with_summaries(query), model=model, prefetch=False)
    result = await ChatService(build_chat_graph(deps, InMemorySaver())).ask(
        "default", "THR-OV", "¿Qué margen tuvo?"
    )
    assert result["trace"][0]["tool"] == "get_overview"
    assert result["unsupported_citations"] == [C1]


def test_get_overview_returns_generated_summary_with_full_ids(query: QueryService) -> None:
    overview = _with_summaries(query).get_overview("default", "DOC-000001")
    assert overview["generated"] is True and "NO se cita" in overview["note"]
    assert f"[{C1}]" in overview["document"] and "[c0001]" not in overview["document"]
    assert "error" in query.get_overview("default", "DOC-000001")  # sin capa: aviso claro
