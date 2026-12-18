"""DTOs de la API (pydantic). El dominio no conoce estos tipos."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from wiki_agentica.domain.markdown import clean_title
from wiki_agentica.domain.models import IngestionJob, JobEvent, Locator, SearchHit, Section


class JobAccepted(BaseModel):
    job_id: str
    state: str
    events_url: str


class JobOut(BaseModel):
    job_id: str
    workspace_id: str
    state: str
    doc_id: str | None
    original_name: str
    attempts: int
    error: str | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, job: IngestionJob) -> JobOut:
        return cls(
            job_id=job.job_id,
            workspace_id=job.workspace_id,
            state=job.state.value,
            doc_id=job.doc_id,
            original_name=job.original_name,
            attempts=job.attempts,
            error=job.error,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )


class EventOut(BaseModel):
    ts: datetime
    state: str
    message: str
    data: dict[str, Any]

    @classmethod
    def of(cls, event: JobEvent) -> EventOut:
        return cls(ts=event.ts, state=event.state.value, message=event.message, data=event.data)


class JobDetail(JobOut):
    events: list[EventOut]
    validation_report: dict[str, Any] | None


class ReviewIn(BaseModel):
    decision: Literal["approve", "reject"]
    reviewer: str = Field(min_length=1, max_length=100)
    notes: str = Field(default="", max_length=2000)


class LocatorOut(BaseModel):
    kind: str
    pages: list[int] = []
    sheets: list[str] = []
    slides: list[int] = []

    @classmethod
    def of(cls, locator: Locator) -> LocatorOut:
        return cls(
            kind=locator.kind.value,
            pages=list(locator.pages),
            sheets=list(locator.sheets),
            slides=list(locator.slides),
        )


class SearchHitOut(BaseModel):
    chunk_id: str
    doc_id: str
    title: str
    heading_path: list[str]
    snippet: str
    score: float
    locator: LocatorOut
    verification: str

    @classmethod
    def of(cls, hit: SearchHit) -> SearchHitOut:
        return cls(
            chunk_id=hit.chunk_id,
            doc_id=hit.doc_id,
            title=clean_title(hit.title),
            heading_path=list(hit.heading_path),
            snippet=hit.snippet,
            score=hit.score,
            locator=LocatorOut.of(hit.locator),
            verification=hit.verification.value,
        )


class SectionOut(BaseModel):
    doc_id: str
    version: int
    section_id: str
    heading_path: list[str]
    content: str
    chunk_ids: list[str]
    locator: LocatorOut

    @classmethod
    def of(cls, section: Section) -> SectionOut:
        return cls(
            doc_id=section.doc_id,
            version=section.version,
            section_id=section.section_id,
            heading_path=list(section.heading_path),
            content=section.content,
            chunk_ids=list(section.chunk_ids),
            locator=LocatorOut.of(section.locator),
        )


class DocumentOut(BaseModel):
    doc_id: str
    workspace_id: str
    title: str
    current_version: int
    publication_status: str
    source_format: str | None = None
    verification: str | None = None
    published_at: datetime | None = None
    chunk_count: int | None = None


# --------------------------------------------------------------------- proyectos (ADR-038)


class ProjectIn(BaseModel):
    name: str
    topic: str = ""
    context: str = ""
    doc_ids: list[str]


class ProjectPatch(BaseModel):
    name: str | None = None
    topic: str | None = None
    context: str | None = None
    doc_ids: list[str] | None = None


class ProjectOut(BaseModel):
    id: str
    workspace_id: str
    name: str
    topic: str
    context: str
    doc_ids: list[str]
    created_at: datetime
    updated_at: datetime


class ThreadOut(BaseModel):
    thread_id: str
    project_id: str
    title: str
    created_at: datetime
    updated_at: datetime


class ThreadPatch(BaseModel):
    title: str


class TurnOut(BaseModel):
    seq: int
    question: str
    answer: str
    citations: list[dict[str, Any]]
    warnings: list[str]
    evidence_insufficient: bool
    created_at: datetime


class ThreadDetailOut(BaseModel):
    thread: ThreadOut
    turns: list[TurnOut]


class NoteIn(BaseModel):
    text: str
    source_thread: str | None = Field(default=None, max_length=64)


class NoteOut(BaseModel):
    id: str
    project_id: str
    text: str
    source_thread: str | None
    created_at: datetime


class PolicyIn(BaseModel):
    scope: Literal["global", "project"] = "global"
    project_id: str | None = None
    title: str
    text: str
    enabled: bool = True


class PolicyPatch(BaseModel):
    title: str | None = None
    text: str | None = None
    enabled: bool | None = None


class PolicyOut(BaseModel):
    id: str
    scope: str
    project_id: str | None
    title: str
    text: str
    enabled: bool
    created_at: datetime


class FixedRuleOut(BaseModel):
    id: str
    title: str
    description: str
    enforcement: str


class GuardrailsIO(BaseModel):
    strict_citations: bool
