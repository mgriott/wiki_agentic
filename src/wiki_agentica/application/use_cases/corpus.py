"""Casos de uso sobre el corpus: validación reproducible (§13.3) y reindexado (§17)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from wiki_agentica.application.ports import CorpusStore, MetadataStore, SearchIndex
from wiki_agentica.application.ports.search import IndexedDocument
from wiki_agentica.domain.chunking import chunk_markdown
from wiki_agentica.domain.metadata import classification_of, layout_errors, schema_errors
from wiki_agentica.domain.pages import PageMap
from wiki_agentica.domain.provenance import build_provenance
from wiki_agentica.domain.states import (
    DEFAULT_CLASSIFICATION,
    Classification,
    PublicationStatus,
    SourceFormat,
    Verification,
)


@dataclass(frozen=True, slots=True)
class CorpusIssue:
    doc_id: str
    errors: tuple[str, ...]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CorpusReport:
    checked: int
    issues: tuple[CorpusIssue, ...] = field(default=())

    @property
    def ok(self) -> bool:
        """Sin errores; las advertencias no impiden el resultado correcto."""
        return not any(issue.errors for issue in self.issues)


def validate_corpus(
    workspace_id: str, metadata: MetadataStore, corpus: CorpusStore
) -> CorpusReport:
    """Recorre todos los YAML (guía §5.3): legibilidad, esquema, IDs únicos, ubicación de los
    archivos, archivos existentes y hashes reales. Un YAML roto se informa y la revisión sigue."""
    entries = metadata.scan(workspace_id)
    errors_by: dict[str, list[str]] = {}
    warnings_by: dict[str, list[str]] = defaultdict(list)
    seen: set[str] = set()
    by_sha: dict[str, list[str]] = defaultdict(list)
    for entry in entries:
        if entry.data is None:
            errors_by[entry.name] = [entry.error or "YAML ilegible"]
            continue
        meta = entry.data
        doc_id = str(meta.get("id", entry.name))
        errors = list(schema_errors(meta))
        if doc_id in seen:
            errors.append("id duplicado")
        seen.add(doc_id)
        if meta.get("workspace") != workspace_id:
            errors.append(f"workspace {meta.get('workspace')!r} ≠ {workspace_id!r}")
        if not errors:
            errors += layout_errors(meta, entry.name)
        if not errors:
            errors += _file_errors(meta, corpus)
            by_sha[meta["source"]["sha256"]].append(doc_id)
        errors_by.setdefault(doc_id, []).extend(errors)
    for sha, doc_ids in by_sha.items():
        if len(doc_ids) > 1:  # la ingesta deduplica por hash: esto indica una copia manual
            for doc_id in doc_ids:
                others = ", ".join(d for d in doc_ids if d != doc_id)
                warnings_by[doc_id].append(f"mismo original (SHA-256 {sha[:12]}…) que {others}")
    issues = tuple(
        CorpusIssue(key, tuple(errors_by.get(key, ())), tuple(warnings_by.get(key, ())))
        for key in sorted(set(errors_by) | set(warnings_by))
        if errors_by.get(key) or warnings_by.get(key)
    )
    return CorpusReport(len(entries), issues)


def _file_errors(meta: dict[str, Any], corpus: CorpusStore) -> list[str]:
    errors: list[str] = []
    checks = (
        ("source", meta["source"]["file"], meta["source"]["sha256"]),
        ("content", meta["content"]["file"], meta["content"]["sha256"]),
    )
    for name, path, expected in checks:
        if not corpus.exists(path):
            errors.append(f"{name}: falta {path}")
            continue
        # el contenido se compara por su cuerpo canónico (sin el envoltorio Obsidian, ADR-021)
        actual = corpus.body_sha256(path) if name == "content" else corpus.sha256(path)
        if actual != expected:
            errors.append(f"{name}: el SHA-256 de {path} no coincide con los metadatos")
    artifact = meta["ingestion"].get("artifact")
    if artifact and not corpus.exists(artifact):
        errors.append(f"artifact: falta {artifact}")
    return errors


def reindex_workspace(
    workspace_id: str,
    metadata: MetadataStore,
    corpus: CorpusStore,
    index: SearchIndex,
    *,
    max_chars: int,
) -> int:
    """Reconstruye el índice desde el corpus publicado. Determinista: mismos fragmentos."""
    count = 0
    published = {d.doc_id for d in index.list_documents(workspace_id)}
    for meta in metadata.list_all(workspace_id):
        if meta.get("publication", {}).get("status") != PublicationStatus.PUBLISHED.value:
            continue
        doc_id = meta["id"]
        fmt = SourceFormat(meta["source"]["format"])
        markdown = corpus.read_body(meta["content"]["file"])
        artifact_path = meta["ingestion"].get("artifact")
        artifact = corpus.read_artifact(artifact_path) if artifact_path else None
        starts = meta["content"].get("page_starts")
        provenance = build_provenance(artifact, fmt, PageMap(tuple(starts)) if starts else None)
        chunking = meta.get("chunking") or {}
        chunks = chunk_markdown(
            markdown,
            doc_id=doc_id,
            version=meta["version"]["number"],
            source_sha256=meta["source"]["sha256"],
            provenance=provenance,
            max_chars=int(chunking.get("max_chars", max_chars)),
        )
        index.publish(
            IndexedDocument(
                doc_id=doc_id,
                workspace_id=workspace_id,
                title=meta["title"],
                version=meta["version"]["number"],
                source_format=fmt,
                verification=Verification(meta["publication"]["verification"]),
                published_at=datetime.fromisoformat(meta["publication"]["published_at"]),
                chunk_count=len(chunks),
                classification=Classification(
                    classification_of(meta) or DEFAULT_CLASSIFICATION.value
                ),
                original_name=meta["source"].get("original_name", ""),
            ),
            chunks,
        )
        published.discard(doc_id)
        count += 1
    for orphan in published:  # en el índice pero no en el corpus publicado
        index.remove(workspace_id, orphan)
    return count
