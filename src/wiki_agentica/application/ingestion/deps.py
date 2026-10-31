"""Dependencias (puertos) que usan los nodos del grafo de ingesta."""

from __future__ import annotations

from dataclasses import dataclass

from wiki_agentica.application.ingestion.config import IngestionConfig
from wiki_agentica.application.ports import (
    Clock,
    CorpusStore,
    DocumentConverter,
    DocumentRepository,
    EventPublisher,
    FormatDetector,
    JobRepository,
    MetadataStore,
    ReferenceExtractor,
    RelationStore,
    SearchIndex,
)


@dataclass(frozen=True, slots=True)
class IngestionDeps:
    jobs: JobRepository
    documents: DocumentRepository
    corpus: CorpusStore
    metadata: MetadataStore
    converter: DocumentConverter
    reference: ReferenceExtractor
    detector: FormatDetector
    index: SearchIndex
    relations: RelationStore
    events: EventPublisher
    clock: Clock
    config: IngestionConfig
