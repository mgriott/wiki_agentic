"""Arnés para probar el grafo de ingesta: corpus real en disco + conversor e índice falsos."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver

from tests.fakes.external import FakeConverter
from tests.fakes.stores import (
    InMemoryDocumentRepository,
    InMemoryEventPublisher,
    InMemoryJobRepository,
    InMemoryRelationStore,
    InMemorySearchIndex,
)
from tests.fakes.system import FakeClock, SequentialIds
from wiki_agentica.adapters.outbound.extractors.reference import CompositeReferenceExtractor
from wiki_agentica.adapters.outbound.filesystem.corpus import FilesystemCorpusStore
from wiki_agentica.adapters.outbound.filesystem.metadata import YamlMetadataStore
from wiki_agentica.adapters.outbound.formats.signature_detector import SignatureFormatDetector
from wiki_agentica.application.ingestion.config import IngestionConfig
from wiki_agentica.application.ingestion.deps import IngestionDeps
from wiki_agentica.application.ingestion.graph import build_ingestion_graph
from wiki_agentica.application.ingestion.runner import IngestionRunner, RunOutcome
from wiki_agentica.application.ports import SearchIndex
from wiki_agentica.domain.models import IngestionJob
from wiki_agentica.domain.policies import FormatPolicy, PublicationPolicy
from wiki_agentica.domain.states import JobState, PublicationPolicyMode, SourceFormat

ALL_FORMATS = [f for f in SourceFormat if f is not SourceFormat.LEGACY_OLE]


@dataclass
class Harness:
    root: Path
    converter: FakeConverter = field(default_factory=FakeConverter)
    index: SearchIndex = field(default_factory=InMemorySearchIndex)
    mode: PublicationPolicyMode = PublicationPolicyMode.PROVISIONAL
    checkpointer: InMemorySaver = field(default_factory=InMemorySaver)

    def __post_init__(self) -> None:
        self.clock = FakeClock()
        self.ids = SequentialIds()
        self.jobs = InMemoryJobRepository()
        self.documents = InMemoryDocumentRepository()
        self.events = InMemoryEventPublisher()
        self.relations = InMemoryRelationStore()
        self.corpus = FilesystemCorpusStore(self.root)
        self.metadata = YamlMetadataStore(self.root)
        self.config = IngestionConfig(
            format_policy=FormatPolicy.of(ALL_FORMATS, 10 * 1024 * 1024),
            publication_policy=PublicationPolicy(self.mode),
            convert_initial_backoff_s=0.001,
        )
        self.runner = self.build_runner()

    def deps(self) -> IngestionDeps:
        return IngestionDeps(
            jobs=self.jobs,
            documents=self.documents,
            corpus=self.corpus,
            metadata=self.metadata,
            converter=self.converter,
            reference=CompositeReferenceExtractor(),
            detector=SignatureFormatDetector(),
            index=self.index,
            relations=self.relations,
            events=self.events,
            clock=self.clock,
            config=self.config,
        )

    def build_runner(self, **overrides: Any) -> IngestionRunner:
        deps = replace(self.deps(), **overrides)
        return IngestionRunner(build_ingestion_graph(deps, self.checkpointer), deps)

    def submit(self, source: Path, **job_fields: Any) -> str:
        job_id = self.ids.new_job_id()
        staged = self.corpus.stage_upload("default", job_id, source.name, source.read_bytes())
        now = self.clock.now()
        self.jobs.add(
            IngestionJob(
                job_id, "default", JobState.RECEIVED, now, now, source.name, staged, **job_fields
            )
        )
        return job_id

    async def ingest(self, source: Path, **job_fields: Any) -> RunOutcome:
        return await self.runner.run(self.submit(source, **job_fields))

    def states(self, job_id: str) -> list[str]:
        return [e.state.value for e in self.jobs.list_events(job_id)]
