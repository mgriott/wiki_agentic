"""Comportamiento mínimo de los fakes en el que se apoyarán las pruebas de grafos."""

from __future__ import annotations

import asyncio
import hashlib
from datetime import UTC, datetime

import pytest

from tests.fakes.stores import (
    InMemoryCorpusStore,
    InMemoryDocumentRepository,
    InMemoryEventPublisher,
    InMemoryJobRepository,
    InMemorySearchIndex,
)
from wiki_agentica.application.ports.search import IndexedDocument, SearchQuery
from wiki_agentica.domain.models import (
    Chunk,
    Document,
    DocumentPaths,
    DocumentVersion,
    IngestionJob,
    JobEvent,
    Locator,
)
from wiki_agentica.domain.states import JobState, LocatorKind, SourceFormat, Verification

NOW = datetime(2026, 10, 15, 12, 0, tzinfo=UTC)
SHA = "a" * 64


def _chunk(doc_id: str, ordinal: int, content: str) -> Chunk:
    return Chunk(
        doc_id=doc_id,
        version=1,
        ordinal=ordinal,
        section_id="s0001",
        heading_path=("Título",),
        content=content,
        char_start=0,
        char_end=len(content),
        locator=Locator(LocatorKind.PAGES, pages=(1,)),
        source_sha256=SHA,
    )


def _indexed(ws: str, doc_id: str) -> IndexedDocument:
    return IndexedDocument(doc_id, ws, "Doc", 1, SourceFormat.PDF, Verification.VERIFIED, NOW, 1)


def test_corpus_keeps_original_bytes_and_hash() -> None:
    store = InMemoryCorpusStore()
    staged = store.stage_upload("default", "JOB-1", "../../evil/Rapture.pdf", b"%PDF-1.7 data")
    assert staged == "workspaces/default/staging/JOB-1/Rapture.pdf"
    committed = store.commit_source("default", "DOC-000001", staged, "Rapture.pdf", "abc")
    assert store.sha256(committed) == hashlib.sha256(b"%PDF-1.7 data").hexdigest()


def test_document_repository_dedups_by_hash_within_workspace() -> None:
    repo = InMemoryDocumentRepository()
    doc_id = repo.allocate_doc_id()
    assert doc_id == "DOC-000001"
    repo.save(Document(doc_id, "default", "Rapture", 1))
    repo.add_version(
        DocumentVersion(doc_id, 1, SHA, "Rapture.pdf", SourceFormat.PDF, 10, DocumentPaths("x"))
    )
    assert repo.find_by_sha256("default", SHA) is not None
    assert repo.find_by_sha256("otro", SHA) is None
    assert repo.allocate_doc_id() == "DOC-000002"


def test_job_queue_excludes_terminal_and_paused() -> None:
    repo = InMemoryJobRepository()
    for i, state in enumerate([JobState.RECEIVED, JobState.NEEDS_REVIEW, JobState.PUBLISHED]):
        repo.add(IngestionJob(f"JOB-{i}", "default", state, NOW, NOW, "a.pdf", "x"))
    assert [j.job_id for j in repo.list_pending("default")] == ["JOB-0"]


def test_search_is_scoped_to_workspace_and_replaces_versions() -> None:
    index = InMemorySearchIndex()
    index.publish(_indexed("default", "DOC-000001"), [_chunk("DOC-000001", 0, "ventas anuales")])
    index.publish(_indexed("otro", "DOC-000002"), [_chunk("DOC-000002", 0, "ventas secretas")])
    hits = index.search(SearchQuery("default", "ventas"))
    assert [h.doc_id for h in hits] == ["DOC-000001"]
    index.publish(_indexed("default", "DOC-000001"), [_chunk("DOC-000001", 0, "compras")])
    assert index.search(SearchQuery("default", "ventas")) == []
    assert index.count_documents("default") == 1


@pytest.mark.asyncio
async def test_event_subscription_ends_on_terminal_state() -> None:
    bus = InMemoryEventPublisher()
    received: list[JobState] = []

    async def consume() -> None:
        async for event in bus.subscribe("JOB-1"):
            received.append(event.state)

    task = asyncio.create_task(consume())
    await asyncio.sleep(0)
    for state in (JobState.EXTRACTED, JobState.PUBLISHED, JobState.FAILED):
        await bus.publish(JobEvent("JOB-1", NOW, state, state.value))
    await asyncio.wait_for(task, timeout=1)
    assert received == [JobState.EXTRACTED, JobState.PUBLISHED]
