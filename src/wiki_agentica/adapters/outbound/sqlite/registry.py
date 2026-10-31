"""Registro transaccional en ``registry.sqlite`` (§15.1): implementa los repositorios."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from wiki_agentica.adapters.outbound.sqlite.connection import Database
from wiki_agentica.domain.identifiers import format_doc_id
from wiki_agentica.domain.models import (
    Document,
    DocumentPaths,
    DocumentVersion,
    IngestionJob,
    JobEvent,
    Workspace,
)
from wiki_agentica.domain.states import (
    JobState,
    PublicationStatus,
    SourceFormat,
    ValidationStatus,
)

MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE workspaces (
        id TEXT PRIMARY KEY,
        slug TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE sequences (name TEXT PRIMARY KEY, value INTEGER NOT NULL);
    CREATE TABLE documents (
        doc_id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL REFERENCES workspaces(id),
        title TEXT NOT NULL,
        current_version INTEGER NOT NULL,
        publication_status TEXT NOT NULL
    );
    CREATE TABLE document_versions (
        doc_id TEXT NOT NULL REFERENCES documents(doc_id),
        version INTEGER NOT NULL,
        source_sha256 TEXT NOT NULL,
        original_name TEXT NOT NULL,
        format TEXT NOT NULL,
        size_bytes INTEGER NOT NULL,
        source_path TEXT NOT NULL,
        markdown_path TEXT,
        artifact_path TEXT,
        metadata_path TEXT,
        validation_status TEXT NOT NULL,
        published_at TEXT,
        supersedes INTEGER,
        PRIMARY KEY (doc_id, version)
    );
    CREATE INDEX ix_versions_sha ON document_versions(source_sha256);
    CREATE TABLE jobs (
        job_id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL REFERENCES workspaces(id),
        doc_id TEXT,
        state TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0,
        error TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        original_name TEXT NOT NULL,
        staging_path TEXT NOT NULL,
        replaces_doc_id TEXT,
        expect_sha256 TEXT
    );
    CREATE INDEX ix_jobs_ws_created ON jobs(workspace_id, created_at);
    CREATE TABLE events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id TEXT NOT NULL REFERENCES jobs(job_id),
        ts TEXT NOT NULL,
        state TEXT NOT NULL,
        message TEXT NOT NULL,
        data TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX ix_events_job ON events(job_id, id);
    """,
    # F2-E4: trabajos de edición desde la bóveda Obsidian
    """
    ALTER TABLE jobs ADD COLUMN kind TEXT NOT NULL DEFAULT 'upload';
    """,
    # Ingesta por lotes: hash del original en el trabajo (duplicados en curso, omitir conocidos)
    """
    ALTER TABLE jobs ADD COLUMN source_sha256 TEXT;
    ALTER TABLE jobs ADD COLUMN classification TEXT;
    CREATE INDEX ix_jobs_ws_sha ON jobs(workspace_id, source_sha256);
    """,
)


def _ts(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value is not None else None


def _req_dt(value: str) -> datetime:
    return datetime.fromisoformat(value)


class SqliteRegistry:
    """Implementa ``WorkspaceRepository``, ``JobRepository`` y ``DocumentRepository``."""

    def __init__(self, db: Database) -> None:
        self.db = db

    # -------------------------------------------------------------- workspaces

    def get_workspace(self, workspace_id: str) -> Workspace | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
        return _workspace(row) if row else None

    def add_workspace(self, workspace: Workspace) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO workspaces(id, slug, name, created_at) VALUES (?, ?, ?, ?)",
                (workspace.id, workspace.slug, workspace.name, _ts(workspace.created_at)),
            )

    def list_workspaces(self) -> list[Workspace]:
        with self.db.read() as conn:
            rows = conn.execute("SELECT * FROM workspaces ORDER BY created_at").fetchall()
        return [_workspace(r) for r in rows]

    # -------------------------------------------------------------- trabajos

    def add_job(self, job: IngestionJob) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """INSERT INTO jobs(job_id, workspace_id, doc_id, state, attempts, error,
                   created_at, updated_at, original_name, staging_path, replaces_doc_id,
                   expect_sha256, kind, source_sha256, classification)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                _job_row(job),
            )

    def get_job(self, job_id: str) -> IngestionJob | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        return _job(row) if row else None

    def update_job(self, job: IngestionJob) -> None:
        with self.db.transaction() as conn:
            cur = conn.execute(
                """UPDATE jobs SET workspace_id=?, doc_id=?, state=?, attempts=?, error=?,
                   created_at=?, updated_at=?, original_name=?, staging_path=?,
                   replaces_doc_id=?, expect_sha256=?, kind=?, source_sha256=?,
                   classification=? WHERE job_id=?""",
                (*_job_row(job)[1:], job.job_id),
            )
            if cur.rowcount != 1:
                raise KeyError(job.job_id)

    def list_jobs(self, workspace_id: str, limit: int = 50) -> list[IngestionJob]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE workspace_id=? ORDER BY created_at DESC, job_id DESC "
                "LIMIT ?",
                (workspace_id, limit),
            ).fetchall()
        return [_job(r) for r in rows]

    def list_pending_jobs(self, workspace_id: str) -> list[IngestionJob]:
        excluded = [s.value for s in JobState if s.is_terminal or s.is_paused]
        marks = ",".join("?" * len(excluded))
        with self.db.read() as conn:
            rows = conn.execute(
                f"SELECT * FROM jobs WHERE workspace_id=? AND state NOT IN ({marks}) "
                "ORDER BY created_at, job_id",
                (workspace_id, *excluded),
            ).fetchall()
        return [_job(r) for r in rows]

    def find_jobs_by_sha256(self, workspace_id: str, sha256: str) -> list[IngestionJob]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE workspace_id=? AND source_sha256=? "
                "ORDER BY created_at DESC, job_id DESC",
                (workspace_id, sha256),
            ).fetchall()
        return [_job(r) for r in rows]

    def append_event(self, event: JobEvent) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO events(job_id, ts, state, message, data) VALUES (?,?,?,?,?)",
                (
                    event.job_id,
                    _ts(event.ts),
                    event.state.value,
                    event.message,
                    json.dumps(event.data, ensure_ascii=False, default=str),
                ),
            )

    def list_events(self, job_id: str) -> list[JobEvent]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM events WHERE job_id=? ORDER BY id", (job_id,)
            ).fetchall()
        return [
            JobEvent(
                r["job_id"],
                _req_dt(r["ts"]),
                JobState(r["state"]),
                r["message"],
                json.loads(r["data"]),
            )
            for r in rows
        ]

    # -------------------------------------------------------------- documentos

    def allocate_doc_id(self) -> str:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO sequences(name, value) VALUES ('doc', 1) "
                "ON CONFLICT(name) DO UPDATE SET value = value + 1"
            )
            value = conn.execute("SELECT value FROM sequences WHERE name='doc'").fetchone()[0]
        return format_doc_id(int(value))

    def find_by_sha256(self, workspace_id: str, sha256: str) -> DocumentVersion | None:
        with self.db.read() as conn:
            row = conn.execute(
                """SELECT v.* FROM document_versions v JOIN documents d USING (doc_id)
                   WHERE d.workspace_id=? AND v.source_sha256=?
                   ORDER BY v.version DESC LIMIT 1""",
                (workspace_id, sha256),
            ).fetchone()
        return _version(row) if row else None

    def get_document(self, doc_id: str) -> Document | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM documents WHERE doc_id=?", (doc_id,)).fetchone()
        return _document(row) if row else None

    def save_document(self, document: Document) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """INSERT INTO documents(doc_id, workspace_id, title, current_version,
                   publication_status) VALUES (?,?,?,?,?)
                   ON CONFLICT(doc_id) DO UPDATE SET workspace_id=excluded.workspace_id,
                   title=excluded.title, current_version=excluded.current_version,
                   publication_status=excluded.publication_status""",
                (
                    document.doc_id,
                    document.workspace_id,
                    document.title,
                    document.current_version,
                    document.publication_status.value,
                ),
            )

    def add_version(self, version: DocumentVersion) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """INSERT INTO document_versions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                _version_row(version),
            )

    def update_version(self, version: DocumentVersion) -> None:
        row = _version_row(version)
        with self.db.transaction() as conn:
            cur = conn.execute(
                """UPDATE document_versions SET source_sha256=?, original_name=?, format=?,
                   size_bytes=?, source_path=?, markdown_path=?, artifact_path=?,
                   metadata_path=?, validation_status=?, published_at=?, supersedes=?
                   WHERE doc_id=? AND version=?""",
                (*row[2:], row[0], row[1]),
            )
            if cur.rowcount != 1:
                raise KeyError((version.doc_id, version.version))

    def get_version(self, doc_id: str, version: int) -> DocumentVersion | None:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM document_versions WHERE doc_id=? AND version=?", (doc_id, version)
            ).fetchone()
        return _version(row) if row else None

    def list_documents(self, workspace_id: str) -> list[Document]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM documents WHERE workspace_id=? ORDER BY doc_id", (workspace_id,)
            ).fetchall()
        return [_document(r) for r in rows]


# ------------------------------------------------------------------ vistas por puerto


class SqliteWorkspaceRepository:
    def __init__(self, registry: SqliteRegistry) -> None:
        self._r = registry

    def get(self, workspace_id: str) -> Workspace | None:
        return self._r.get_workspace(workspace_id)

    def add(self, workspace: Workspace) -> None:
        self._r.add_workspace(workspace)

    def list(self) -> list[Workspace]:
        return self._r.list_workspaces()


class SqliteJobRepository:
    def __init__(self, registry: SqliteRegistry) -> None:
        self._r = registry

    def add(self, job: IngestionJob) -> None:
        self._r.add_job(job)

    def get(self, job_id: str) -> IngestionJob | None:
        return self._r.get_job(job_id)

    def update(self, job: IngestionJob) -> None:
        self._r.update_job(job)

    def list_by_workspace(self, workspace_id: str, limit: int = 50) -> list[IngestionJob]:
        return self._r.list_jobs(workspace_id, limit)

    def list_pending(self, workspace_id: str) -> list[IngestionJob]:
        return self._r.list_pending_jobs(workspace_id)

    def find_by_sha256(self, workspace_id: str, sha256: str) -> list[IngestionJob]:
        return self._r.find_jobs_by_sha256(workspace_id, sha256)

    def append_event(self, event: JobEvent) -> None:
        self._r.append_event(event)

    def list_events(self, job_id: str) -> list[JobEvent]:
        return self._r.list_events(job_id)


class SqliteDocumentRepository:
    def __init__(self, registry: SqliteRegistry) -> None:
        self._r = registry

    def allocate_doc_id(self) -> str:
        return self._r.allocate_doc_id()

    def find_by_sha256(self, workspace_id: str, sha256: str) -> DocumentVersion | None:
        return self._r.find_by_sha256(workspace_id, sha256)

    def get(self, doc_id: str) -> Document | None:
        return self._r.get_document(doc_id)

    def save(self, document: Document) -> None:
        self._r.save_document(document)

    def add_version(self, version: DocumentVersion) -> None:
        self._r.add_version(version)

    def update_version(self, version: DocumentVersion) -> None:
        self._r.update_version(version)

    def get_version(self, doc_id: str, version: int) -> DocumentVersion | None:
        return self._r.get_version(doc_id, version)

    def list_by_workspace(self, workspace_id: str) -> list[Document]:
        return self._r.list_documents(workspace_id)


# ------------------------------------------------------------------ mapeos


def _workspace(row: sqlite3.Row) -> Workspace:
    return Workspace(row["id"], row["slug"], row["name"], _req_dt(row["created_at"]))


def _job_row(job: IngestionJob) -> tuple[object, ...]:
    return (
        job.job_id,
        job.workspace_id,
        job.doc_id,
        job.state.value,
        job.attempts,
        job.error,
        _ts(job.created_at),
        _ts(job.updated_at),
        job.original_name,
        job.staging_path,
        job.replaces_doc_id,
        job.expect_sha256,
        job.kind,
        job.source_sha256,
        job.classification,
    )


def _job(row: sqlite3.Row) -> IngestionJob:
    return IngestionJob(
        job_id=row["job_id"],
        workspace_id=row["workspace_id"],
        state=JobState(row["state"]),
        created_at=_req_dt(row["created_at"]),
        updated_at=_req_dt(row["updated_at"]),
        original_name=row["original_name"],
        staging_path=row["staging_path"],
        doc_id=row["doc_id"],
        attempts=row["attempts"],
        error=row["error"],
        replaces_doc_id=row["replaces_doc_id"],
        expect_sha256=row["expect_sha256"],
        kind=row["kind"],
        source_sha256=row["source_sha256"],
        classification=row["classification"],
    )


def _document(row: sqlite3.Row) -> Document:
    return Document(
        row["doc_id"],
        row["workspace_id"],
        row["title"],
        row["current_version"],
        PublicationStatus(row["publication_status"]),
    )


def _version_row(v: DocumentVersion) -> tuple[object, ...]:
    return (
        v.doc_id,
        v.version,
        v.source_sha256,
        v.original_name,
        v.format.value,
        v.size_bytes,
        v.paths.source,
        v.paths.markdown,
        v.paths.artifact,
        v.paths.metadata,
        v.validation_status.value,
        _ts(v.published_at),
        v.supersedes,
    )


def _version(row: sqlite3.Row) -> DocumentVersion:
    return DocumentVersion(
        doc_id=row["doc_id"],
        version=row["version"],
        source_sha256=row["source_sha256"],
        original_name=row["original_name"],
        format=SourceFormat(row["format"]),
        size_bytes=row["size_bytes"],
        paths=DocumentPaths(
            source=row["source_path"],
            markdown=row["markdown_path"],
            artifact=row["artifact_path"],
            metadata=row["metadata_path"],
        ),
        validation_status=ValidationStatus(row["validation_status"]),
        published_at=_dt(row["published_at"]),
        supersedes=row["supersedes"],
    )
