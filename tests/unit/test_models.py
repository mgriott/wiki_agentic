from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from tests.fakes.system import FakeClock
from wiki_agentica.domain.errors import DomainError, InvalidStateTransitionError
from wiki_agentica.domain.models import (
    Chunk,
    Document,
    DocumentPaths,
    DocumentVersion,
    IngestionJob,
    Locator,
)
from wiki_agentica.domain.states import (
    JobState,
    LocatorKind,
    PublicationStatus,
    SourceFormat,
)

SHA = "152f937573b4008198952f2b71492c20a8b05a95bc4a401d132e768c269fa79b"


def _job(clock: FakeClock) -> IngestionJob:
    now = clock.now()
    return IngestionJob(
        job_id="JOB-01JABCDEFGHJKMNPQRSTVWXYZ0",
        workspace_id="default",
        state=JobState.RECEIVED,
        created_at=now,
        updated_at=now,
        original_name="Rapture.pdf",
        staging_path="workspaces/default/staging/JOB-1/Rapture.pdf",
    )


def test_job_transition_returns_new_instance(clock: FakeClock) -> None:
    job = _job(clock)
    later = clock.now()
    moved = job.transition_to(JobState.EXTRACTED, later)
    assert job.state is JobState.RECEIVED
    assert moved.state is JobState.EXTRACTED
    assert moved.updated_at == later
    assert moved.thread_id == job.job_id


def test_job_invalid_transition_raises(clock: FakeClock) -> None:
    with pytest.raises(InvalidStateTransitionError):
        _job(clock).transition_to(JobState.PUBLISHED, clock.now())


def test_retry_increments_attempts_and_clears_error(clock: FakeClock) -> None:
    failed = _job(clock).transition_to(JobState.FAILED, clock.now(), error="docling timeout")
    assert failed.error == "docling timeout"
    retried = failed.transition_to(JobState.RECEIVED, clock.now())
    assert retried.attempts == 1
    assert retried.error is None


def test_naive_datetimes_are_rejected(clock: FakeClock) -> None:
    with pytest.raises(DomainError):
        _job(clock).transition_to(JobState.EXTRACTED, datetime(2026, 1, 1))


def test_document_version_validates_hash_and_exposes_sha12() -> None:
    version = DocumentVersion(
        doc_id="DOC-000001",
        version=1,
        source_sha256=SHA,
        original_name="Rapture.pdf",
        format=SourceFormat.PDF,
        size_bytes=169882,
        paths=DocumentPaths(source="workspaces/default/sources/DOC-000001/x.pdf"),
    )
    assert version.sha12 == "152f937573b4"  # el brief §14 dice 152f93757350 (errata)
    with pytest.raises(DomainError):
        DocumentVersion(
            doc_id="DOC-000001",
            version=1,
            source_sha256="abc",
            original_name="x",
            format=SourceFormat.PDF,
            size_bytes=1,
            paths=DocumentPaths(source="x"),
        )


def test_document_publication_follows_rules() -> None:
    doc = Document("DOC-000001", "default", "Rapture", 1)
    published = doc.with_publication(PublicationStatus.PUBLISHED)
    assert published.publication_status is PublicationStatus.PUBLISHED
    with pytest.raises(InvalidStateTransitionError):
        published.with_publication(PublicationStatus.QUARANTINED)


def test_chunk_id_and_locator() -> None:
    chunk = Chunk(
        doc_id="DOC-000001",
        version=1,
        ordinal=3,
        section_id="s0002",
        heading_path=("Rapture", "Introducción"),
        content="texto",
        char_start=10,
        char_end=15,
        locator=Locator(LocatorKind.PAGES, pages=(3, 4)),
        source_sha256=SHA,
    )
    assert chunk.chunk_id == "DOC-000001@v1#c0003"
    assert chunk.locator.to_dict() == {"pages": [3, 4]}
    assert Locator(LocatorKind.SECTION).to_dict() == {}
    with pytest.raises(DomainError):
        replace(chunk, char_start=20)


def test_fake_clock_is_monotonic(clock: FakeClock) -> None:
    a, b = clock.now(), clock.now()
    assert b - a == timedelta(seconds=1)
