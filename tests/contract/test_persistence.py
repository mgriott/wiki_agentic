"""Registro SQLite, corpus en disco y metadatos YAML contra sus puertos."""

from __future__ import annotations

import hashlib
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest

from wiki_agentica.adapters.outbound.filesystem.corpus import (
    FilesystemCorpusStore,
    sanitize_filename,
)
from wiki_agentica.adapters.outbound.filesystem.metadata import YamlMetadataStore
from wiki_agentica.adapters.outbound.sqlite.connection import Database
from wiki_agentica.adapters.outbound.sqlite.registry import (
    MIGRATIONS,
    SqliteDocumentRepository,
    SqliteJobRepository,
    SqliteRegistry,
    SqliteWorkspaceRepository,
)
from wiki_agentica.application import ports
from wiki_agentica.domain.models import (
    Document,
    DocumentPaths,
    DocumentVersion,
    IngestionJob,
    JobEvent,
    Workspace,
)
from wiki_agentica.domain.states import JobState, PublicationStatus, SourceFormat

NOW = datetime(2026, 10, 15, 12, 0, tzinfo=UTC)
SHA = hashlib.sha256(b"original").hexdigest()


@pytest.fixture
def registry(tmp_path: Path) -> SqliteRegistry:
    reg = SqliteRegistry(Database(tmp_path / "registry.sqlite", MIGRATIONS))
    reg.add_workspace(Workspace("default", "default", "Default", NOW))
    return reg


def _job(job_id: str, state: JobState = JobState.RECEIVED, minute: int = 0) -> IngestionJob:
    at = NOW.replace(minute=minute)
    return IngestionJob(job_id, "default", state, at, at, "a.pdf", f"staging/{job_id}/a.pdf")


def test_ports_are_implemented(registry: SqliteRegistry, tmp_path: Path) -> None:
    assert isinstance(SqliteWorkspaceRepository(registry), ports.WorkspaceRepository)
    assert isinstance(SqliteJobRepository(registry), ports.JobRepository)
    assert isinstance(SqliteDocumentRepository(registry), ports.DocumentRepository)
    assert isinstance(FilesystemCorpusStore(tmp_path), ports.CorpusStore)
    assert isinstance(YamlMetadataStore(tmp_path), ports.MetadataStore)


def test_wal_and_migrations_are_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "r.sqlite"
    db = Database(path, MIGRATIONS)
    with db.read() as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)
    db.close()
    Database(path, MIGRATIONS).close()  # reabrir no vuelve a migrar


def test_jobs_roundtrip_queue_and_events(registry: SqliteRegistry) -> None:
    jobs = SqliteJobRepository(registry)
    jobs.add(_job("JOB-B", minute=2))
    jobs.add(_job("JOB-A", minute=1))
    jobs.add(_job("JOB-P", JobState.NEEDS_REVIEW, minute=0))
    jobs.add(_job("JOB-D", JobState.PUBLISHED, minute=3))
    assert [j.job_id for j in jobs.list_pending("default")] == ["JOB-A", "JOB-B"]
    moved = jobs.get("JOB-A").transition_to(JobState.EXTRACTED, NOW)  # type: ignore[union-attr]
    jobs.update(moved.assign_document("DOC-000001"))
    loaded = jobs.get("JOB-A")
    assert loaded == moved.assign_document("DOC-000001")
    assert [j.job_id for j in jobs.list_by_workspace("default", limit=2)] == ["JOB-D", "JOB-B"]
    jobs.append_event(JobEvent("JOB-A", NOW, JobState.EXTRACTED, "convertido", {"s": 61.2}))
    events = jobs.list_events("JOB-A")
    assert events[0].data == {"s": 61.2}
    with pytest.raises(KeyError):
        jobs.update(_job("JOB-NO"))


def test_jobs_found_by_source_sha256(registry: SqliteRegistry) -> None:
    jobs = SqliteJobRepository(registry)
    sha = "a" * 64
    jobs.add(_job("JOB-1", JobState.QUARANTINED, minute=1).with_source_sha256(sha))
    jobs.add(_job("JOB-2", minute=2))
    jobs.update(jobs.get("JOB-2").with_source_sha256(sha))  # type: ignore[union-attr]
    jobs.add(_job("JOB-3", minute=3).with_source_sha256("b" * 64))
    found = jobs.find_by_sha256("default", sha)
    assert [j.job_id for j in found] == ["JOB-2", "JOB-1"]  # más reciente primero
    assert found[0].source_sha256 == sha
    assert jobs.find_by_sha256("otro", sha) == []


def test_documents_versions_and_dedup(registry: SqliteRegistry) -> None:
    docs = SqliteDocumentRepository(registry)
    assert [docs.allocate_doc_id() for _ in range(3)] == ["DOC-000001", "DOC-000002", "DOC-000003"]
    doc = Document("DOC-000001", "default", "Rapture", 1)
    docs.save(doc)
    version = DocumentVersion(
        "DOC-000001", 1, SHA, "Rapture.pdf", SourceFormat.PDF, 8, DocumentPaths("s/x.pdf")
    )
    docs.add_version(version)
    assert docs.find_by_sha256("default", SHA) == version
    assert docs.find_by_sha256("default", "0" * 64) is None
    published = doc.with_publication(PublicationStatus.PUBLISHED)
    docs.save(published)
    assert docs.get("DOC-000001") == published
    assert docs.list_by_workspace("default") == [published]
    updated = DocumentVersion(
        "DOC-000001",
        1,
        SHA,
        "Rapture.pdf",
        SourceFormat.PDF,
        8,
        DocumentPaths("s/x.pdf", markdown="k/DOC-000001.md"),
        published_at=NOW,
    )
    docs.update_version(updated)
    assert docs.get_version("DOC-000001", 1) == updated


def test_doc_ids_are_unique_under_concurrency(registry: SqliteRegistry) -> None:
    docs = SqliteDocumentRepository(registry)
    out: list[str] = []
    threads = [
        threading.Thread(target=lambda: out.append(docs.allocate_doc_id())) for _ in range(20)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(set(out)) == 20


def test_failed_transaction_rolls_back(registry: SqliteRegistry) -> None:
    with pytest.raises(RuntimeError), registry.db.transaction() as conn:
        conn.execute("INSERT INTO sequences(name, value) VALUES ('x', 1)")
        raise RuntimeError
    with registry.db.read() as conn:
        assert conn.execute("SELECT count(*) FROM sequences WHERE name='x'").fetchone()[0] == 0


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\x\\Informe Final (v2).pdf", "Informe Final (v2).pdf"),
        ("año\x00\x1f.pdf", "año.pdf"),
        ("..", "archivo"),
        ("a" * 300 + ".pdf", "a" * 146 + ".pdf"),
        ("rm -rf $HOME;.docx", "rm -rf _HOME_.docx"),
    ],
)
def test_sanitize_filename(raw: str, clean: str) -> None:
    assert sanitize_filename(raw) == clean


def test_corpus_lifecycle(tmp_path: Path) -> None:
    store = FilesystemCorpusStore(tmp_path)
    staged = store.stage_upload("default", "JOB-1", "../Rapture.pdf", b"original")
    assert staged == "workspaces/default/staging/JOB-1/Rapture.pdf"
    assert store.sha256(staged) == SHA
    source = store.commit_source("default", "DOC-000001", staged, "Rapture.pdf", SHA[:12])
    assert source == f"workspaces/default/sources/DOC-000001/{SHA[:12]}__Rapture.pdf"
    assert store.sha256(source) == SHA  # original intacto
    md = store.write_markdown("default", "DOC-000001", "# Hola\n")
    assert store.read_markdown("default", "DOC-000001") == "# Hola\n"
    assert md.endswith("knowledge/DOC-000001.md")
    art = store.write_artifact("default", "DOC-000001", SHA[:12], {"texts": ["ñ"]})
    assert store.read_artifact(art) == {"texts": ["ñ"]}
    store.write_report("default", "DOC-000001", "JOB-1", {"decision": "pass"})
    store.write_index_page("default", "# Índice\n")
    assert (tmp_path / "workspaces/default/index.md").read_text() == "# Índice\n"
    store.discard_staging("default", "JOB-1")
    assert not (tmp_path / staged).exists()
    assert not list(tmp_path.rglob("*.tmp"))


def test_quarantine_moves_file_with_report(tmp_path: Path) -> None:
    store = FilesystemCorpusStore(tmp_path)
    staged = store.stage_upload("default", "JOB-2", "malo.pdf", b"x")
    folder = store.quarantine("default", "DOC-000002", "abc", staged, {"errors": ["vacío"]})
    assert (tmp_path / folder / "malo.pdf").exists()
    assert "vacío" in (tmp_path / folder / "report.json").read_text()
    assert not (tmp_path / staged).exists()


def test_resolve_rejects_escape(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        FilesystemCorpusStore(tmp_path / "data").resolve("../fuera.txt")


def test_yaml_metadata_roundtrip_preserves_order_and_unicode(tmp_path: Path) -> None:
    store = YamlMetadataStore(tmp_path)
    meta = {"schema_version": 1, "id": "DOC-000002", "title": "Año fiscal", "source": {"pages": 2}}
    rel = store.write("default", "DOC-000002", meta)
    store.write("default", "DOC-000001", {"id": "DOC-000001"})
    text = (tmp_path / rel).read_text(encoding="utf-8")
    assert text.startswith("schema_version: 1\nid: DOC-000002\n")
    assert "Año fiscal" in text
    assert store.read("default", "DOC-000002") == meta
    assert store.read("default", "DOC-000404") is None
    assert [m["id"] for m in store.list_all("default")] == ["DOC-000001", "DOC-000002"]
