from __future__ import annotations

from pathlib import Path

import pytest

from tests.fakes.system import FakeClock, SequentialIds
from wiki_agentica.adapters.outbound.sqlite.projects import SqliteProjectStore
from wiki_agentica.application.projects import ProjectService
from wiki_agentica.domain.errors import NotFoundError, ProjectValidationError
from wiki_agentica.domain.projects import PolicyScope

PUBLISHED = {"default": {"DOC-000001", "DOC-000002"}}


@pytest.fixture
def service(tmp_path: Path) -> ProjectService:
    store = SqliteProjectStore.open(str(tmp_path / "p.sqlite"))
    return ProjectService(store, FakeClock(), SequentialIds(), lambda ws: PUBLISHED.get(ws, set()))


def _new(service: ProjectService) -> str:
    return service.create_project("default", "Tesis", "tema", "contexto", ["DOC-000001"]).id


def test_create_requires_published_documents(service: ProjectService) -> None:
    with pytest.raises(ProjectValidationError, match="DOC-000099"):
        service.create_project("default", "x", "", "", ["DOC-000099"])
    with pytest.raises(ProjectValidationError):
        service.create_project("default", "", "", "", ["DOC-000001"])
    assert service.list_projects("default") == []


def test_update_changes_only_what_is_given(service: ProjectService) -> None:
    pid = _new(service)
    updated = service.update_project(pid, context="nuevo", doc_ids=["DOC-000002"])
    assert (updated.name, updated.context, updated.doc_ids) == ("Tesis", "nuevo", ("DOC-000002",))
    with pytest.raises(ProjectValidationError):
        service.update_project(pid, doc_ids=["DOC-000077"])
    with pytest.raises(NotFoundError):
        service.update_project("PRJ-nope", name="x")


def test_project_is_scoped_to_its_workspace(service: ProjectService) -> None:
    pid = _new(service)
    with pytest.raises(NotFoundError):
        service.get_project(pid, "otro")


def test_context_merges_policies_notes_and_guardrail(service: ProjectService) -> None:
    pid = _new(service)
    service.add_policy(PolicyScope.GLOBAL, "Tono", "formal")
    service.add_policy(PolicyScope.PROJECT, "Formato", "listas", project_id=pid)
    off = service.add_policy(PolicyScope.GLOBAL, "Apagada", "x", enabled=False)
    service.add_note(pid, "el usuario prefiere tablas")
    ctx = service.context(pid)
    assert [p.title for p in ctx.policies] == ["Tono", "Formato"]  # globales primero, sin apagadas
    assert [n.text for n in ctx.notes] == ["el usuario prefiere tablas"]
    assert ctx.strict_citations is True  # encendido por defecto
    service.set_strict_citations(False)
    assert service.context(pid).strict_citations is False
    updated = service.update_policy(off.id, enabled=True)
    assert updated.enabled and [p.title for p in service.context(pid).policies][-1] != ""


def test_project_policy_needs_a_project(service: ProjectService) -> None:
    with pytest.raises(ProjectValidationError):
        service.add_policy(PolicyScope.PROJECT, "t", "x")
    with pytest.raises(NotFoundError):
        service.add_policy(PolicyScope.PROJECT, "t", "x", project_id="PRJ-nope")
    glob = service.add_policy(PolicyScope.GLOBAL, "t", "x", project_id="ignorado")
    assert glob.project_id is None


def test_notes_belong_to_their_project(service: ProjectService) -> None:
    a, b = _new(service), _new(service)
    note = service.add_note(a, "texto", source_thread="THR-1")
    with pytest.raises(NotFoundError):
        service.delete_note(b, note.id)
    service.delete_note(a, note.id)
    assert service.list_notes(a) == []


def test_record_turn_creates_the_thread_and_numbers_turns(service: ProjectService) -> None:
    pid = _new(service)
    service.record_turn(
        pid, "THR-1", "¿Qué dice el sello cuatro?", "r1", [{"chunk_id": "c"}], [], False
    )
    service.record_turn(pid, "THR-1", "otra", "r2", [], ["aviso"], True)
    assert [t.seq for t in service.turns(pid, "THR-1")] == [1, 2]
    assert service.list_threads(pid)[0].title == "¿Qué dice el sello cuatro?"
    assert service.thread_belongs_elsewhere(_new(service), "THR-1") is True
    assert service.thread_belongs_elsewhere(pid, "THR-1") is False
    renamed = service.rename_thread(pid, "THR-1", "Mi hilo")
    assert renamed.title == "Mi hilo"
    service.delete_thread(pid, "THR-1")
    with pytest.raises(NotFoundError):
        service.turns(pid, "THR-1")


def test_delete_project_returns_its_threads(service: ProjectService) -> None:
    pid = _new(service)
    service.record_turn(pid, "THR-9", "p", "r", [], [], False)
    assert service.delete_project(pid) == ["THR-9"]
    with pytest.raises(NotFoundError):
        service.get_project(pid)
