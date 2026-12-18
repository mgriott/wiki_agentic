from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from wiki_agentica.adapters.outbound.sqlite.projects import SqliteProjectStore
from wiki_agentica.application.ports import ProjectStore
from wiki_agentica.domain.projects import (
    Policy,
    PolicyScope,
    Project,
    ProjectNote,
    ThreadInfo,
    ThreadTurn,
)

T0 = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


@pytest.fixture
def store(tmp_path: Path) -> SqliteProjectStore:
    return SqliteProjectStore.open(str(tmp_path / "db" / "projects.sqlite"))


def _project(
    pid: str = "PRJ-1", docs: tuple[str, ...] = ("DOC-000001",), ws: str = "default"
) -> Project:
    return Project(pid, ws, "Tesis", "tema", "contexto", docs, T0, T0)


def test_implements_the_port(store: SqliteProjectStore) -> None:
    assert isinstance(store, ProjectStore)


def test_project_roundtrip_update_and_listing(store: SqliteProjectStore) -> None:
    store.add_project(_project("PRJ-1", ("DOC-000002", "DOC-000001")))
    store.add_project(
        Project(
            "PRJ-2",
            "default",
            "Otro",
            "",
            "",
            ("DOC-000003",),
            T0 + timedelta(hours=1),
            T0 + timedelta(hours=1),
        )
    )
    store.add_project(_project("PRJ-3", ws="otro"))
    got = store.get_project("PRJ-1")
    assert got is not None and got.doc_ids == ("DOC-000002", "DOC-000001")  # conserva el orden
    assert [p.id for p in store.list_projects("default")] == ["PRJ-2", "PRJ-1"]
    store.update_project(
        Project(
            "PRJ-1", "default", "Nuevo", "t2", "c2", ("DOC-000009",), T0, T0 + timedelta(days=1)
        )
    )
    updated = store.get_project("PRJ-1")
    assert updated is not None and (updated.name, updated.doc_ids) == ("Nuevo", ("DOC-000009",))
    assert store.list_projects("default")[0].id == "PRJ-1"  # el recién editado primero
    assert store.get_project("NOPE") is None


def test_policies_scopes_and_active_order(store: SqliteProjectStore) -> None:
    store.add_project(_project("PRJ-1"))
    store.add_project(_project("PRJ-2"))
    store.add_policy(Policy("POL-1", PolicyScope.PROJECT, "PRJ-1", "del proyecto", "a", True, T0))
    store.add_policy(
        Policy("POL-2", PolicyScope.GLOBAL, None, "global", "b", True, T0 + timedelta(seconds=1))
    )
    store.add_policy(Policy("POL-3", PolicyScope.GLOBAL, None, "apagada", "c", False, T0))
    store.add_policy(Policy("POL-4", PolicyScope.PROJECT, "PRJ-2", "de otro", "d", True, T0))
    assert [p.id for p in store.active_policies("PRJ-1")] == ["POL-2", "POL-1"]  # globales primero
    assert [p.id for p in store.list_policies(PolicyScope.GLOBAL)] == ["POL-3", "POL-2"]
    assert [p.id for p in store.list_policies(PolicyScope.PROJECT, "PRJ-2")] == ["POL-4"]
    p = store.get_policy("POL-3")
    assert p is not None
    store.update_policy(
        Policy(p.id, p.scope, p.project_id, "ahora activa", p.text, True, p.created_at)
    )
    assert "POL-3" in [x.id for x in store.active_policies("PRJ-1")]
    store.delete_policy("POL-3")
    assert store.get_policy("POL-3") is None


def test_notes(store: SqliteProjectStore) -> None:
    store.add_project(_project())
    store.add_note(ProjectNote("NOT-1", "PRJ-1", "prefiere tablas", "THR-1", T0))
    store.add_note(ProjectNote("NOT-2", "PRJ-1", "otra", None, T0 + timedelta(seconds=1)))
    assert [n.id for n in store.list_notes("PRJ-1")] == ["NOT-1", "NOT-2"]
    store.delete_note("NOT-1")
    assert [n.id for n in store.list_notes("PRJ-1")] == ["NOT-2"]


def test_threads_turns_and_citations_survive(store: SqliteProjectStore) -> None:
    store.add_project(_project())
    info = ThreadInfo("THR-1", "PRJ-1", "¿Qué es el sello?", T0, T0)
    assert store.ensure_thread(info) == info
    again = store.ensure_thread(ThreadInfo("THR-1", "PRJ-1", "otro título", T0, T0))
    assert again.title == "¿Qué es el sello?"  # idempotente: no sobrescribe
    cite = {
        "chunk_id": "DOC-000001@v1#c0001",
        "title": "Doc",
        "pages": [3],
        "verification": "verified",
    }
    later = T0 + timedelta(minutes=5)
    store.add_turn(
        ThreadTurn(
            "THR-1", 1, "p", "respuesta [DOC-000001@v1#c0001]", (cite,), ("aviso",), False, later
        )
    )
    turns = store.list_turns("THR-1")
    assert turns[0].citations == (cite,) and turns[0].warnings == ("aviso",)
    thread = store.get_thread("THR-1")
    assert thread is not None and thread.updated_at == later
    store.rename_thread("THR-1", "Renombrado")
    assert store.list_threads("PRJ-1")[0].title == "Renombrado"
    assert store.project_thread_ids() == {"THR-1"}


def test_delete_project_cascades_and_returns_threads(store: SqliteProjectStore) -> None:
    store.add_project(_project("PRJ-1"))
    store.add_project(_project("PRJ-2"))
    store.add_policy(Policy("POL-1", PolicyScope.PROJECT, "PRJ-1", "t", "x", True, T0))
    store.add_note(ProjectNote("NOT-1", "PRJ-1", "n", None, T0))
    store.ensure_thread(ThreadInfo("THR-1", "PRJ-1", "t", T0, T0))
    store.add_turn(ThreadTurn("THR-1", 1, "p", "r", (), (), False, T0))
    store.ensure_thread(ThreadInfo("THR-2", "PRJ-2", "t", T0, T0))
    assert store.delete_project("PRJ-1") == ["THR-1"]
    assert store.get_project("PRJ-1") is None
    assert store.list_notes("PRJ-1") == [] and store.get_policy("POL-1") is None
    assert store.list_turns("THR-1") == []
    assert store.project_thread_ids() == {"THR-2"}  # el otro proyecto no se toca


def test_settings_default_and_overwrite(store: SqliteProjectStore) -> None:
    assert store.get_setting("strict_citations", "1") == "1"
    store.set_setting("strict_citations", "0")
    store.set_setting("strict_citations", "0")
    assert store.get_setting("strict_citations", "1") == "0"


def test_data_persists_across_reopen(tmp_path: Path) -> None:
    path = str(tmp_path / "p.sqlite")
    first = SqliteProjectStore.open(path)
    first.add_project(_project())
    first.db.close()
    assert SqliteProjectStore.open(path).get_project("PRJ-1") is not None
