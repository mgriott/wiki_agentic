"""Los fakes implementan los puertos: chequeo en runtime (Protocol) y estático (mypy)."""

from __future__ import annotations

import pytest

from tests.fakes.external import (
    FakeChatModelProvider,
    FakeConverter,
    FakeEmbedder,
    FakeFormatDetector,
    FakeReferenceExtractor,
)
from tests.fakes.stores import (
    InMemoryCorpusStore,
    InMemoryDocumentRepository,
    InMemoryEventPublisher,
    InMemoryJobRepository,
    InMemoryMetadataStore,
    InMemoryRelationStore,
    InMemorySearchIndex,
    InMemoryWorkspaceRepository,
)
from tests.fakes.system import FakeClock, SequentialIds
from wiki_agentica.adapters.outbound.system.clock import SystemClock, UlidGenerator
from wiki_agentica.application import ports

# Asignaciones tipadas: mypy falla si un fake deja de cumplir su puerto.
_clock: ports.Clock = FakeClock()
_ids: ports.IdGenerator = SequentialIds()
_converter: ports.DocumentConverter = FakeConverter()
_embedder: ports.Embedder = FakeEmbedder()
_reference: ports.ReferenceExtractor = FakeReferenceExtractor()
_detector: ports.FormatDetector = FakeFormatDetector()
_llm: ports.ChatModelProvider = FakeChatModelProvider()
_corpus: ports.CorpusStore = InMemoryCorpusStore()
_metadata: ports.MetadataStore = InMemoryMetadataStore()
_workspaces: ports.WorkspaceRepository = InMemoryWorkspaceRepository()
_jobs: ports.JobRepository = InMemoryJobRepository()
_documents: ports.DocumentRepository = InMemoryDocumentRepository()
_index: ports.SearchIndex = InMemorySearchIndex()
_relations: ports.RelationStore = InMemoryRelationStore()
_events: ports.EventPublisher = InMemoryEventPublisher()
_sys_clock: ports.Clock = SystemClock()
_ulids: ports.IdGenerator = UlidGenerator()


@pytest.mark.parametrize(
    ("impl", "port"),
    [
        (_clock, ports.Clock),
        (_sys_clock, ports.Clock),
        (_ids, ports.IdGenerator),
        (_ulids, ports.IdGenerator),
        (_converter, ports.DocumentConverter),
        (_reference, ports.ReferenceExtractor),
        (_detector, ports.FormatDetector),
        (_llm, ports.ChatModelProvider),
        (_corpus, ports.CorpusStore),
        (_metadata, ports.MetadataStore),
        (_workspaces, ports.WorkspaceRepository),
        (_jobs, ports.JobRepository),
        (_documents, ports.DocumentRepository),
        (_index, ports.SearchIndex),
        (_relations, ports.RelationStore),
        (_events, ports.EventPublisher),
    ],
)
def test_implementation_satisfies_port(impl: object, port: type) -> None:
    assert isinstance(impl, port)
