"""Chat de proyecto (ADR-038/039/040): alcance, orientación, guardarraíl y registro de hilos."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from tests.fakes.llm import ScriptedChatModel, call
from tests.fakes.stores import (
    InMemoryCorpusStore,
    InMemoryMetadataStore,
    InMemoryRelationStore,
    InMemorySearchIndex,
)
from tests.fakes.system import FakeClock, SequentialIds
from wiki_agentica.adapters.outbound.sqlite.projects import SqliteProjectStore
from wiki_agentica.application.chat.graph import build_chat_graph
from wiki_agentica.application.chat.nodes import BLOCKED_WARNING, ChatDeps
from wiki_agentica.application.chat.prompts import INSUFFICIENT_MARKER
from wiki_agentica.application.chat.query import QueryService
from wiki_agentica.application.chat.service import ChatService
from wiki_agentica.application.ports.search import IndexedDocument
from wiki_agentica.application.projects import ProjectService
from wiki_agentica.domain.models import Chunk, Locator
from wiki_agentica.domain.projects import PolicyScope
from wiki_agentica.domain.states import LocatorKind, SourceFormat, Verification

NOW = datetime(2026, 12, 18, tzinfo=UTC)
C1 = "DOC-000001@v1#c0000"
C2 = "DOC-000002@v1#c0000"


def _chunk(doc: str, text: str) -> Chunk:
    return Chunk(
        doc, 1, 0, "s0001", ("Informe",), text, 0, len(text),
        Locator(LocatorKind.PAGES, pages=(1,)), "a" * 64,
    )  # fmt: skip


@pytest.fixture
def query() -> QueryService:
    index = InMemorySearchIndex()
    for doc_id, title, text in (
        ("DOC-000001", "Informe anual", "La facturación alcanzó 1250 millones en 2024."),
        ("DOC-000002", "Manual de vuelo", "El procedimiento de aterrizaje exige flaps al 30 %."),
    ):
        index.publish(
            IndexedDocument(
                doc_id, "default", title, 1, SourceFormat.PDF, Verification.VERIFIED, NOW, 1
            ),
            [_chunk(doc_id, text)],
        )
    return QueryService(
        index, InMemoryRelationStore(), InMemoryMetadataStore(), InMemoryCorpusStore()
    )


@pytest.fixture
def projects(tmp_path: Path) -> ProjectService:
    store = SqliteProjectStore.open(str(tmp_path / "p.sqlite"))
    published = lambda ws: {"DOC-000001", "DOC-000002"}  # noqa: E731
    return ProjectService(store, FakeClock(NOW), SequentialIds(), published)


def _chat(
    query: QueryService, projects: ProjectService, model: ScriptedChatModel | None
) -> ChatService:
    deps = ChatDeps(query=query, model=model, projects=projects)
    return ChatService(build_chat_graph(deps, InMemorySaver()), projects=projects)


def _project(projects: ProjectService, docs: list[str] | None = None) -> str:
    return projects.create_project(
        "default",
        "Finanzas",
        "resultados 2024",
        "Informe para el directorio.",
        docs or ["DOC-000001"],
    ).id


async def test_project_chat_only_sees_its_documents(
    query: QueryService, projects: ProjectService
) -> None:
    pid = _project(projects)
    model = ScriptedChatModel(
        script=[
            call("search_knowledge", query="aterrizaje flaps"),
            call("read_passage", "c2", chunk_id=C2),
            call("list_documents", "c3"),
            AIMessage(f"{INSUFFICIENT_MARKER}: no hay datos."),
        ]
    )
    result = await _chat(query, projects, model).ask("default", "THR-1", "¿Flaps?", project_id=pid)
    system = model.seen[0][0]
    assert isinstance(system, SystemMessage)
    assert "DOC-000001: Informe anual" in system.text and "DOC-000002" not in system.text
    tools = [m for m in model.seen[-1] if isinstance(m, ToolMessage)]
    assert "DOC-000002" not in tools[0].text  # la búsqueda no lo devuelve
    assert "no pertenece a los documentos de este proyecto" in tools[1].text  # id adivinado
    assert "DOC-000002" not in tools[2].text  # tampoco aparece en el listado
    assert result["evidence_insufficient"] is True


async def test_chat_without_project_is_unchanged(
    query: QueryService, projects: ProjectService
) -> None:
    model = ScriptedChatModel(
        script=[call("search_knowledge", query="aterrizaje"), AIMessage(f"Flaps al 30 % [{C2}].")]
    )
    result = await _chat(query, projects, model).ask("default", "THR-1", "¿Flaps?")
    system = model.seen[0][0]
    assert isinstance(system, SystemMessage)
    assert "REGLAS DEL PROYECTO" not in system.text and "DOC-000002: Manual de vuelo" in system.text
    assert [c["chunk_id"] for c in result["citations"]] == [C2]
    assert projects.project_thread_ids() == set()  # nada se registra sin proyecto


async def test_prompt_carries_rules_context_policies_and_notes(
    query: QueryService, projects: ProjectService
) -> None:
    pid = _project(projects)
    projects.add_policy(PolicyScope.GLOBAL, "Tono", "Responde en tono formal.")
    projects.add_policy(PolicyScope.PROJECT, "Formato", "Usa listas con viñetas.", project_id=pid)
    projects.add_policy(PolicyScope.GLOBAL, "Apagada", "NO DEBE APARECER", enabled=False)
    projects.add_note(pid, "El directorio prefiere cifras en millones.")
    model = ScriptedChatModel(
        script=[call("search_knowledge", query="x"), AIMessage(f"{INSUFFICIENT_MARKER}: nada.")]
    )
    await _chat(query, projects, model).ask("default", "THR-1", "¿Resultado?", project_id=pid)
    text = model.seen[0][0].text
    assert "REGLAS DEL PROYECTO «Finanzas»" in text and "NO son evidencia" in text
    assert "resultados 2024" in text and "Informe para el directorio." in text
    assert text.index("Responde en tono formal.") < text.index(
        "Usa listas con viñetas."
    )  # globales primero
    assert "NO DEBE APARECER" not in text
    assert "El directorio prefiere cifras en millones." in text
    assert "no anulan las reglas anteriores" in text


async def test_edits_apply_on_the_next_turn(query: QueryService, projects: ProjectService) -> None:
    pid = _project(projects)
    model = ScriptedChatModel(
        script=[AIMessage(f"{INSUFFICIENT_MARKER}: a."), AIMessage(f"{INSUFFICIENT_MARKER}: b.")]
    )
    chat = _chat(query, projects, model)
    await chat.ask("default", "THR-1", "uno", project_id=pid)
    projects.add_note(pid, "nota nueva")
    projects.update_project(pid, doc_ids=["DOC-000001", "DOC-000002"])
    await chat.ask("default", "THR-1", "dos", project_id=pid)
    assert "nota nueva" not in model.seen[0][0].text and "DOC-000002" not in model.seen[0][0].text
    assert (
        "nota nueva" in model.seen[1][0].text
        and "DOC-000002: Manual de vuelo" in model.seen[1][0].text
    )


async def test_strict_guardrail_blocks_invented_citations(
    query: QueryService, projects: ProjectService
) -> None:
    pid = _project(projects)
    bad = lambda: AIMessage("Dato inventado [DOC-000009@v1#c0001].")  # noqa: E731
    model = ScriptedChatModel(script=[call("search_knowledge", query="facturación"), bad(), bad()])
    chat = _chat(query, projects, model)
    result = await chat.ask("default", "THR-1", "¿Facturación?", project_id=pid)
    assert result["answer"].startswith(INSUFFICIENT_MARKER)
    assert "DOC-000009" not in result["answer"]
    assert [c["chunk_id"] for c in result["citations"]] == [C1]  # la fuente real, no lo inventado
    assert result["unsupported_citations"] == [] and result["evidence_insufficient"] is True
    assert BLOCKED_WARNING in result["warnings"]
    history = await chat.history("THR-1")
    assert all("DOC-000009" not in m["content"] for m in history)  # el historial no lo conserva


async def test_strict_guardrail_blocks_uncited_answers_and_can_be_turned_off(
    query: QueryService, projects: ProjectService
) -> None:
    pid = _project(projects)
    uncited = lambda: AIMessage("La facturación fue de 1250 millones.")  # noqa: E731
    model = ScriptedChatModel(
        script=[call("search_knowledge", query="facturación"), uncited(), uncited()]
    )
    blocked = await _chat(query, projects, model).ask("default", "THR-1", "¿?", project_id=pid)
    assert (
        blocked["answer"].startswith(INSUFFICIENT_MARKER) and BLOCKED_WARNING in blocked["warnings"]
    )

    projects.set_strict_citations(False)
    model2 = ScriptedChatModel(
        script=[call("search_knowledge", query="facturación"), uncited(), uncited()]
    )
    loose = await _chat(query, projects, model2).ask("default", "THR-2", "¿?", project_id=pid)
    assert (
        loose["answer"] == "La facturación fue de 1250 millones."
    )  # como antes: se entrega con aviso
    assert BLOCKED_WARNING not in loose["warnings"]
    assert any("no cita evidencia" in w for w in loose["warnings"])


async def test_valid_answers_pass_the_guardrail(
    query: QueryService, projects: ProjectService
) -> None:
    pid = _project(projects)
    model = ScriptedChatModel(
        script=[call("search_knowledge", query="facturación"), AIMessage(f"1250 millones [{C1}].")]
    )
    result = await _chat(query, projects, model).ask("default", "THR-1", "¿?", project_id=pid)
    assert BLOCKED_WARNING not in result["warnings"] and "1250" in result["answer"]


async def test_turns_are_saved_in_the_project_thread(
    query: QueryService, projects: ProjectService
) -> None:
    pid = _project(projects)
    model = ScriptedChatModel(
        script=[
            call("search_knowledge", query="facturación"), AIMessage(f"1250 millones [{C1}]."),
            AIMessage(f"{INSUFFICIENT_MARKER}: no sé."),
        ]
    )  # fmt: skip
    chat = _chat(query, projects, model)
    events = [
        e
        async for e in chat.stream(
            "default", "THR-1", "¿Cuánto facturó la empresa?", project_id=pid
        )
    ]
    assert events[-1]["type"] == "final"
    await chat.ask("default", "THR-1", "¿y el margen?", project_id=pid)
    turns = projects.turns(pid, "THR-1")
    assert [t.question for t in turns] == ["¿Cuánto facturó la empresa?", "¿y el margen?"]
    assert turns[0].citations[0]["chunk_id"] == C1 and turns[1].evidence_insufficient is True
    assert projects.list_threads(pid)[0].title == "¿Cuánto facturó la empresa?"
    assert projects.project_thread_ids() == {"THR-1"}


async def test_deleted_project_answers_empty(query: QueryService, projects: ProjectService) -> None:
    pid = _project(projects)
    projects.delete_project(pid)
    model = ScriptedChatModel(script=[])
    result = await _chat(query, projects, model).ask("default", "THR-1", "¿?", project_id=pid)
    assert "No hay documentos" in result["answer"] and model.seen == []


async def test_project_threads_survive_the_retention_prune(
    tmp_path: Path, query: QueryService, projects: ProjectService
) -> None:
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

    from wiki_agentica.bootstrap.container import Container
    from wiki_agentica.bootstrap.settings import Settings

    pid = _project(projects)
    future = FakeClock(datetime.now(UTC) + timedelta(days=90))
    container = Container(Settings(data_dir=tmp_path / "d", chat_retention_days=30), clock=future)
    async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "ck.sqlite")) as saver:
        deps = ChatDeps(
            query=query,
            model=ScriptedChatModel(script=[AIMessage(f"{INSUFFICIENT_MARKER}: a.")] * 2),
            projects=projects,
        )
        chat = ChatService(build_chat_graph(deps, saver), projects=projects)
        await chat.ask("default", "THR-proyecto", "uno", project_id=pid)
        await chat.ask("default", "THR-suelto", "dos")
        removed = await container.prune_chat_threads(saver, chat, projects.project_thread_ids())
        assert removed == 1
        assert await chat.thread_workspace("THR-proyecto") == "default"
        assert await chat.thread_workspace("THR-suelto") is None


async def test_thread_memory_carries_compact_turns_and_builds_conclusions(
    query: QueryService, projects: ProjectService
) -> None:
    """ADR-041: las respuestas anteriores del hilo son memoria; sus citas siguen siendo válidas."""
    pid = _project(projects, ["DOC-000001", "DOC-000002"])
    model = ScriptedChatModel(
        script=[
            call("search_knowledge", query="facturación"),
            AIMessage(f"La facturación fue 1250 millones [{C1}]."),
            # 2.º turno: sin buscar, reutiliza la cita del turno anterior para concluir
            AIMessage(f"Con ese ingreso, el resultado es sólido [{C1}]."),
        ]
    )
    chat = _chat(query, projects, model)
    await chat.ask("default", "THR-1", "¿Cuánto facturó?", project_id=pid)
    second = await chat.ask("default", "THR-1", "¿Y qué concluyes?", project_id=pid)
    assert [c["chunk_id"] for c in second["citations"]] == [C1]  # la evidencia del hilo persiste
    assert BLOCKED_WARNING not in second["warnings"]
    context = model.seen[-1]
    texts = [m.text for m in context if not isinstance(m, SystemMessage)]
    assert "¿Cuánto facturó?" in texts and f"La facturación fue 1250 millones [{C1}]." in texts
    assert not any(
        isinstance(m, ToolMessage) and "search_knowledge" in str(m.name) for m in context[:-1]
    )
    assert "tu memoria" in context[0].text  # el prompt explica que no es evidencia por sí sola


async def test_thread_memory_keeps_the_repaired_answer_and_respects_the_budget(
    query: QueryService, projects: ProjectService
) -> None:
    pid = _project(projects)
    model = ScriptedChatModel(
        script=[
            call("search_knowledge", query="x"),
            AIMessage("Mal [DOC-000009@v1#c0001]."),  # se repara
            AIMessage(f"Bien [{C1}]."),
            AIMessage(f"{INSUFFICIENT_MARKER}: segunda."),
            AIMessage(f"{INSUFFICIENT_MARKER}: tercera."),
        ]
    )
    deps = ChatDeps(query=query, model=model, projects=projects, memory_chars=80)
    chat = ChatService(build_chat_graph(deps, InMemorySaver()), projects=projects)
    await chat.ask("default", "THR-1", "primera pregunta", project_id=pid)
    await chat.ask("default", "THR-1", "segunda pregunta", project_id=pid)
    await chat.ask("default", "THR-1", "tercera pregunta", project_id=pid)
    history = [m.text for m in model.seen[-1] if not isinstance(m, SystemMessage)]
    assert "segunda pregunta" in history  # lo reciente cabe
    assert "primera pregunta" not in history  # lo más antiguo se descarta por el tope
    first_turn = [m.text for m in model.seen[3] if not isinstance(m, SystemMessage)]
    assert "Mal [DOC-000009@v1#c0001]." not in "".join(first_turn)


async def test_zero_memory_budget_sends_no_previous_turns(
    query: QueryService, projects: ProjectService
) -> None:
    pid = _project(projects)
    model = ScriptedChatModel(
        script=[AIMessage(f"{INSUFFICIENT_MARKER}: a."), AIMessage(f"{INSUFFICIENT_MARKER}: b.")]
    )
    deps = ChatDeps(query=query, model=model, projects=projects, memory_chars=0)
    chat = ChatService(build_chat_graph(deps, InMemorySaver()), projects=projects)
    await chat.ask("default", "THR-1", "uno", project_id=pid)
    await chat.ask("default", "THR-1", "dos", project_id=pid)
    sent = [m.text for m in model.seen[-1] if not isinstance(m, SystemMessage)]
    assert "uno" not in sent and sent == ["dos"]
