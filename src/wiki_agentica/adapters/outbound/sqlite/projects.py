"""Proyectos, políticas, notas e hilos en ``projects.sqlite`` (ADR-038)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from wiki_agentica.adapters.outbound.sqlite.connection import Database
from wiki_agentica.domain.projects import (
    Policy,
    PolicyScope,
    Project,
    ProjectNote,
    ThreadInfo,
    ThreadTurn,
)

MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE projects (
        id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL,
        name TEXT NOT NULL,
        topic TEXT NOT NULL,
        context TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX ix_projects_workspace ON projects(workspace_id, updated_at);
    CREATE TABLE project_documents (
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        position INTEGER NOT NULL,
        doc_id TEXT NOT NULL,
        PRIMARY KEY (project_id, doc_id)
    );
    CREATE TABLE policies (
        id TEXT PRIMARY KEY,
        scope TEXT NOT NULL,
        project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
        title TEXT NOT NULL,
        text TEXT NOT NULL,
        enabled INTEGER NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE project_notes (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        text TEXT NOT NULL,
        source_thread TEXT,
        created_at TEXT NOT NULL
    );
    CREATE TABLE threads (
        thread_id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        title TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX ix_threads_project ON threads(project_id, updated_at);
    CREATE TABLE thread_turns (
        thread_id TEXT NOT NULL REFERENCES threads(thread_id) ON DELETE CASCADE,
        seq INTEGER NOT NULL,
        question TEXT NOT NULL,
        answer TEXT NOT NULL,
        citations TEXT NOT NULL,
        warnings TEXT NOT NULL,
        evidence_insufficient INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (thread_id, seq)
    );
    CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """,
)


def _ts(value: datetime) -> str:
    return value.isoformat()


def _policy(row: sqlite3.Row) -> Policy:
    return Policy(
        row["id"],
        PolicyScope(row["scope"]),
        row["project_id"],
        row["title"],
        row["text"],
        bool(row["enabled"]),
        datetime.fromisoformat(row["created_at"]),
    )


def _note(row: sqlite3.Row) -> ProjectNote:
    return ProjectNote(
        row["id"],
        row["project_id"],
        row["text"],
        row["source_thread"],
        datetime.fromisoformat(row["created_at"]),
    )


def _thread(row: sqlite3.Row) -> ThreadInfo:
    return ThreadInfo(
        row["thread_id"],
        row["project_id"],
        row["title"],
        datetime.fromisoformat(row["created_at"]),
        datetime.fromisoformat(row["updated_at"]),
    )


class SqliteProjectStore:
    """Implementa ``ProjectStore``."""

    def __init__(self, db: Database) -> None:
        self.db = db

    @classmethod
    def open(cls, path: str) -> SqliteProjectStore:
        return cls(Database(path, MIGRATIONS))

    # ---------------------------------------------------------------- proyectos

    def add_project(self, project: Project) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO projects (id, workspace_id, name, topic, context, created_at, "
                "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    project.id,
                    project.workspace_id,
                    project.name,
                    project.topic,
                    project.context,
                    _ts(project.created_at),
                    _ts(project.updated_at),
                ),
            )
            self._set_docs(conn, project)

    @staticmethod
    def _set_docs(conn: sqlite3.Connection, project: Project) -> None:
        conn.execute("DELETE FROM project_documents WHERE project_id = ?", (project.id,))
        conn.executemany(
            "INSERT INTO project_documents (project_id, position, doc_id) VALUES (?, ?, ?)",
            [(project.id, i, d) for i, d in enumerate(project.doc_ids)],
        )

    @staticmethod
    def _project(conn: sqlite3.Connection, row: sqlite3.Row) -> Project:
        docs = conn.execute(
            "SELECT doc_id FROM project_documents WHERE project_id = ? ORDER BY position",
            (row["id"],),
        ).fetchall()
        return Project(
            row["id"],
            row["workspace_id"],
            row["name"],
            row["topic"],
            row["context"],
            tuple(d["doc_id"] for d in docs),
            datetime.fromisoformat(row["created_at"]),
            datetime.fromisoformat(row["updated_at"]),
        )

    def get_project(self, project_id: str) -> Project | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            return self._project(conn, row) if row else None

    def list_projects(self, workspace_id: str) -> list[Project]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM projects WHERE workspace_id = ? ORDER BY updated_at DESC, id DESC",
                (workspace_id,),
            ).fetchall()
            return [self._project(conn, r) for r in rows]

    def update_project(self, project: Project) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE projects SET name = ?, topic = ?, context = ?, updated_at = ? WHERE id = ?",
                (project.name, project.topic, project.context, _ts(project.updated_at), project.id),
            )
            self._set_docs(conn, project)

    def delete_project(self, project_id: str) -> list[str]:
        with self.db.transaction() as conn:
            threads = [
                r["thread_id"]
                for r in conn.execute(
                    "SELECT thread_id FROM threads WHERE project_id = ?", (project_id,)
                )
            ]
            conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))  # cascada
            return threads

    # ---------------------------------------------------------------- políticas

    def add_policy(self, policy: Policy) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO policies (id, scope, project_id, title, text, enabled, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    policy.id,
                    policy.scope.value,
                    policy.project_id,
                    policy.title,
                    policy.text,
                    int(policy.enabled),
                    _ts(policy.created_at),
                ),
            )

    def get_policy(self, policy_id: str) -> Policy | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM policies WHERE id = ?", (policy_id,)).fetchone()
            return _policy(row) if row else None

    def list_policies(self, scope: PolicyScope, project_id: str | None = None) -> list[Policy]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM policies WHERE scope = ? AND project_id IS ? "
                "ORDER BY created_at, id",
                (scope.value, project_id),
            ).fetchall()
            return [_policy(r) for r in rows]

    def update_policy(self, policy: Policy) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE policies SET title = ?, text = ?, enabled = ? WHERE id = ?",
                (policy.title, policy.text, int(policy.enabled), policy.id),
            )

    def delete_policy(self, policy_id: str) -> None:
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM policies WHERE id = ?", (policy_id,))

    def active_policies(self, project_id: str) -> list[Policy]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM policies WHERE enabled = 1 AND "
                "(scope = 'global' OR project_id = ?) "
                "ORDER BY CASE scope WHEN 'global' THEN 0 ELSE 1 END, created_at, id",
                (project_id,),
            ).fetchall()
            return [_policy(r) for r in rows]

    # ---------------------------------------------------------------- notas

    def add_note(self, note: ProjectNote) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO project_notes (id, project_id, text, source_thread, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (note.id, note.project_id, note.text, note.source_thread, _ts(note.created_at)),
            )

    def get_note(self, note_id: str) -> ProjectNote | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM project_notes WHERE id = ?", (note_id,)).fetchone()
            return _note(row) if row else None

    def list_notes(self, project_id: str) -> list[ProjectNote]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM project_notes WHERE project_id = ? ORDER BY created_at, id",
                (project_id,),
            ).fetchall()
            return [_note(r) for r in rows]

    def delete_note(self, note_id: str) -> None:
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM project_notes WHERE id = ?", (note_id,))

    # ---------------------------------------------------------------- hilos

    def ensure_thread(self, info: ThreadInfo) -> ThreadInfo:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO threads (thread_id, project_id, title, created_at, "
                "updated_at) VALUES (?, ?, ?, ?, ?)",
                (
                    info.thread_id,
                    info.project_id,
                    info.title,
                    _ts(info.created_at),
                    _ts(info.updated_at),
                ),
            )
            row = conn.execute(
                "SELECT * FROM threads WHERE thread_id = ?", (info.thread_id,)
            ).fetchone()
            return _thread(row)

    def get_thread(self, thread_id: str) -> ThreadInfo | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM threads WHERE thread_id = ?", (thread_id,)).fetchone()
            return _thread(row) if row else None

    def list_threads(self, project_id: str) -> list[ThreadInfo]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM threads WHERE project_id = ? "
                "ORDER BY updated_at DESC, thread_id DESC",
                (project_id,),
            ).fetchall()
            return [_thread(r) for r in rows]

    def rename_thread(self, thread_id: str, title: str) -> None:
        with self.db.transaction() as conn:
            conn.execute("UPDATE threads SET title = ? WHERE thread_id = ?", (title, thread_id))

    def delete_thread(self, thread_id: str) -> None:
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM threads WHERE thread_id = ?", (thread_id,))

    def add_turn(self, turn: ThreadTurn) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO thread_turns (thread_id, seq, question, answer, citations, warnings, "
                "evidence_insufficient, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    turn.thread_id,
                    turn.seq,
                    turn.question,
                    turn.answer,
                    json.dumps(list(turn.citations), ensure_ascii=False, default=str),
                    json.dumps(list(turn.warnings), ensure_ascii=False),
                    int(turn.evidence_insufficient),
                    _ts(turn.created_at),
                ),
            )
            conn.execute(
                "UPDATE threads SET updated_at = ? WHERE thread_id = ?",
                (_ts(turn.created_at), turn.thread_id),
            )

    def list_turns(self, thread_id: str) -> list[ThreadTurn]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM thread_turns WHERE thread_id = ? ORDER BY seq", (thread_id,)
            ).fetchall()
        return [
            ThreadTurn(
                r["thread_id"],
                r["seq"],
                r["question"],
                r["answer"],
                tuple(json.loads(r["citations"])),
                tuple(json.loads(r["warnings"])),
                bool(r["evidence_insufficient"]),
                datetime.fromisoformat(r["created_at"]),
            )
            for r in rows
        ]

    def project_thread_ids(self) -> set[str]:
        with self.db.read() as conn:
            return {r["thread_id"] for r in conn.execute("SELECT thread_id FROM threads")}

    # ---------------------------------------------------------------- ajustes

    def get_setting(self, key: str, default: str) -> str:
        with self.db.read() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
