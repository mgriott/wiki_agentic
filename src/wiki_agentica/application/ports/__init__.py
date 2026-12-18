"""Puertos (``typing.Protocol``) que la aplicación necesita del exterior (§9.3)."""

from wiki_agentica.application.ports.conversion import (
    ConversionError,
    ConversionOptions,
    ConversionResult,
    DocumentConverter,
)
from wiki_agentica.application.ports.events import EventPublisher
from wiki_agentica.application.ports.format_detection import DetectedFormat, FormatDetector
from wiki_agentica.application.ports.llm import ChatModelProvider
from wiki_agentica.application.ports.projects import ProjectStore
from wiki_agentica.application.ports.reference import (
    ReferenceExtractor,
    ReferenceText,
    ReferenceUnit,
)
from wiki_agentica.application.ports.repositories import (
    DocumentRepository,
    JobRepository,
    WorkspaceRepository,
)
from wiki_agentica.application.ports.search import (
    Embedder,
    IndexedDocument,
    RelationStore,
    Reranker,
    SearchIndex,
    SearchQuery,
    SummaryHit,
    SummaryIndex,
    VectorSearch,
)
from wiki_agentica.application.ports.storage import CorpusStore, MetadataStore
from wiki_agentica.application.ports.system import Clock, IdGenerator
from wiki_agentica.application.ports.traces import TraceSink

__all__ = [
    "ChatModelProvider",
    "Clock",
    "ConversionError",
    "ConversionOptions",
    "ConversionResult",
    "CorpusStore",
    "DetectedFormat",
    "DocumentConverter",
    "DocumentRepository",
    "Embedder",
    "EventPublisher",
    "FormatDetector",
    "IdGenerator",
    "IndexedDocument",
    "JobRepository",
    "MetadataStore",
    "ProjectStore",
    "ReferenceExtractor",
    "ReferenceText",
    "ReferenceUnit",
    "RelationStore",
    "Reranker",
    "SearchIndex",
    "SearchQuery",
    "SummaryHit",
    "SummaryIndex",
    "TraceSink",
    "VectorSearch",
    "WorkspaceRepository",
]
