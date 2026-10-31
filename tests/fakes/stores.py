"""Fakes en memoria de los puertos de almacenamiento, registro, índice y eventos."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
from collections import defaultdict
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import Any

from wiki_agentica.adapters.outbound.filesystem.vault_page import rewrite_page
from wiki_agentica.application.ports.search import IndexedDocument, SearchQuery, SummaryHit
from wiki_agentica.application.ports.storage import MetadataEntry, PageWriteResult
from wiki_agentica.domain.identifiers import format_doc_id
from wiki_agentica.domain.models import (
    Chunk,
    Document,
    DocumentVersion,
    IngestionJob,
    JobEvent,
    Locator,
    Relation,
    SearchHit,
    Section,
    Workspace,
)
from wiki_agentica.domain.states import JobState, LocatorKind
from wiki_agentica.domain.vault import body_sha256, compose_page, split_page


class InMemoryCorpusStore:
    """Guarda "archivos" en un diccionario ruta-relativa → bytes."""

    def __init__(self, root: Path = Path("/fake-data")) -> None:
        self.root = root
        self.files: dict[str, bytes] = {}
        self.json_files: dict[str, dict[str, Any]] = {}

    def _ws(self, workspace_id: str, *parts: str) -> str:
        return str(PurePosixPath("workspaces", workspace_id, *parts))

    def resolve(self, relative_path: str) -> Path:
        return self.root / relative_path

    def stage_upload(self, workspace_id: str, job_id: str, filename: str, data: bytes) -> str:
        path = self._ws(workspace_id, "staging", job_id, PurePosixPath(filename).name)
        self.files[path] = data
        return path

    def sha256(self, relative_path: str) -> str:
        return hashlib.sha256(self.files[relative_path]).hexdigest()

    def exists(self, relative_path: str) -> bool:
        return relative_path in self.files

    def write_staging(self, workspace_id: str, job_id: str, name: str, data: bytes) -> str:
        path = self._ws(workspace_id, "staging", job_id, PurePosixPath(name).name)
        self.files[path] = data
        return path

    def read_text(self, relative_path: str) -> str:
        return self.files[relative_path].decode()

    def write_markdown(self, workspace_id: str, doc_id: str, content: str) -> str:
        path = self._ws(workspace_id, "knowledge", f"{doc_id}.md")
        current = split_page(self.files[path].decode()) if path in self.files else None
        if current is not None and current.wrapped:
            content = compose_page(
                current.front_matter or "", current.header or "", content, current.related
            )
        self.files[path] = content.encode()
        return path

    def read_markdown(self, workspace_id: str, doc_id: str) -> str:
        return self.files[self._ws(workspace_id, "knowledge", f"{doc_id}.md")].decode()

    def read_body(self, relative_path: str) -> str:
        return split_page(self.read_text(relative_path)).body

    def body_sha256(self, relative_path: str) -> str:
        return body_sha256(self.read_body(relative_path))

    def write_page(
        self,
        workspace_id: str,
        doc_id: str,
        system: Mapping[str, Any],
        header: str,
        related: str | None,
        expected_body_sha256: str,
    ) -> PageWriteResult:
        path = self._ws(workspace_id, "knowledge", f"{doc_id}.md")
        page, result = rewrite_page(
            self.files[path].decode(), system, header, related, expected_body_sha256
        )
        if page is not None:
            self.files[path] = page.encode()
        return result

    def write_snapshot(self, workspace_id: str, doc_id: str, version: int, body: str) -> str:
        path = self._ws(workspace_id, "artifacts", doc_id, f"v{version}.published.md")
        self.files[path] = body.encode()
        return path

    def read_snapshot(self, workspace_id: str, doc_id: str, version: int) -> str | None:
        path = self._ws(workspace_id, "artifacts", doc_id, f"v{version}.published.md")
        return self.files[path].decode() if path in self.files else None

    def _summaries(self, workspace_id: str, doc_id: str, version: int, partial: bool) -> str:
        suffix = ".partial" if partial else ""
        return self._ws(workspace_id, "artifacts", doc_id, f"v{version}.summaries{suffix}.json")

    def write_summaries(
        self,
        workspace_id: str,
        doc_id: str,
        version: int,
        summaries: Mapping[str, Any],
        *,
        partial: bool = False,
    ) -> str:
        path = self._summaries(workspace_id, doc_id, version, partial)
        self.files[path] = json.dumps(summaries, ensure_ascii=False).encode()
        return path

    def read_summaries(
        self, workspace_id: str, doc_id: str, version: int, *, partial: bool = False
    ) -> dict[str, Any] | None:
        path = self._summaries(workspace_id, doc_id, version, partial)
        return json.loads(self.files[path]) if path in self.files else None

    def discard_partial_summaries(self, workspace_id: str, doc_id: str, version: int) -> None:
        self.files.pop(self._summaries(workspace_id, doc_id, version, True), None)

    def list_notes(self, workspace_id: str) -> list[str]:
        prefix = self._ws(workspace_id, "notes") + "/"
        return sorted(
            p[len(self._ws(workspace_id)) + 1 :]
            for p in self.files
            if p.startswith(prefix) and p.endswith(".md")
        )

    def write_artifact(
        self, workspace_id: str, doc_id: str, sha12: str, artifact: Mapping[str, Any]
    ) -> str:
        path = self._ws(workspace_id, "artifacts", doc_id, f"{sha12}.docling.json")
        self.json_files[path] = copy.deepcopy(dict(artifact))
        return path

    def read_artifact(self, relative_path: str) -> dict[str, Any]:
        return copy.deepcopy(self.json_files[relative_path])

    def commit_source(
        self, workspace_id: str, doc_id: str, staging_path: str, original_name: str, sha12: str
    ) -> str:
        path = self._ws(workspace_id, "sources", doc_id, f"{sha12}__{original_name}")
        self.files[path] = self.files[staging_path]
        return path

    def quarantine(
        self,
        workspace_id: str,
        doc_id: str,
        sha12: str,
        staging_path: str,
        report: Mapping[str, Any],
    ) -> str:
        folder = self._ws(workspace_id, "quarantine", doc_id, sha12)
        self.files[f"{folder}/{PurePosixPath(staging_path).name}"] = self.files.pop(staging_path)
        self.json_files[f"{folder}/report.json"] = dict(report)
        return folder

    def write_report(
        self, workspace_id: str, doc_id: str, job_id: str, report: Mapping[str, Any]
    ) -> str:
        path = self._ws(workspace_id, "reports", doc_id, f"{job_id}.validation.json")
        self.json_files[path] = dict(report)
        return path

    def write_index_page(self, workspace_id: str, content: str) -> str:
        path = self._ws(workspace_id, "index.md")
        self.files[path] = content.encode()
        return path

    def discard_staging(self, workspace_id: str, job_id: str) -> None:
        prefix = self._ws(workspace_id, "staging", job_id) + "/"
        for key in [k for k in self.files if k.startswith(prefix)]:
            del self.files[key]


class InMemoryMetadataStore:
    def __init__(self) -> None:
        self.data: dict[tuple[str, str], dict[str, Any]] = {}

    def write(self, workspace_id: str, doc_id: str, metadata: Mapping[str, Any]) -> str:
        self.data[(workspace_id, doc_id)] = copy.deepcopy(dict(metadata))
        return f"workspaces/{workspace_id}/metadata/{doc_id}.yaml"

    def read(self, workspace_id: str, doc_id: str) -> dict[str, Any] | None:
        found = self.data.get((workspace_id, doc_id))
        return copy.deepcopy(found) if found is not None else None

    def list_all(self, workspace_id: str) -> list[dict[str, Any]]:
        return [copy.deepcopy(v) for (ws, _), v in sorted(self.data.items()) if ws == workspace_id]

    def scan(self, workspace_id: str) -> list[MetadataEntry]:
        return [
            MetadataEntry(f"{doc_id}.yaml", copy.deepcopy(v))
            for (ws, doc_id), v in sorted(self.data.items())
            if ws == workspace_id
        ]


class InMemoryWorkspaceRepository:
    def __init__(self) -> None:
        self.items: dict[str, Workspace] = {}

    def get(self, workspace_id: str) -> Workspace | None:
        return self.items.get(workspace_id)

    def add(self, workspace: Workspace) -> None:
        self.items[workspace.id] = workspace

    def list(self) -> list[Workspace]:
        return list(self.items.values())


class InMemoryJobRepository:
    def __init__(self) -> None:
        self.jobs: dict[str, IngestionJob] = {}
        self.events: dict[str, list[JobEvent]] = defaultdict(list)

    def add(self, job: IngestionJob) -> None:
        if job.job_id in self.jobs:
            raise KeyError(f"job duplicado {job.job_id}")
        self.jobs[job.job_id] = job

    def get(self, job_id: str) -> IngestionJob | None:
        return self.jobs.get(job_id)

    def update(self, job: IngestionJob) -> None:
        if job.job_id not in self.jobs:
            raise KeyError(job.job_id)
        self.jobs[job.job_id] = job

    def list_by_workspace(self, workspace_id: str, limit: int = 50) -> list[IngestionJob]:
        jobs = [j for j in self.jobs.values() if j.workspace_id == workspace_id]
        return sorted(jobs, key=lambda j: j.created_at, reverse=True)[:limit]

    def list_pending(self, workspace_id: str) -> list[IngestionJob]:
        jobs = [
            j
            for j in self.jobs.values()
            if j.workspace_id == workspace_id
            and not j.state.is_terminal
            and j.state is not JobState.NEEDS_REVIEW
        ]
        return sorted(jobs, key=lambda j: j.created_at)

    def find_by_sha256(self, workspace_id: str, sha256: str) -> list[IngestionJob]:
        jobs = [
            j
            for j in self.jobs.values()
            if j.workspace_id == workspace_id and j.source_sha256 == sha256
        ]
        return sorted(jobs, key=lambda j: j.created_at, reverse=True)

    def append_event(self, event: JobEvent) -> None:
        self.events[event.job_id].append(event)

    def list_events(self, job_id: str) -> list[JobEvent]:
        return list(self.events.get(job_id, []))


class InMemoryDocumentRepository:
    def __init__(self) -> None:
        self._seq = 0
        self.documents: dict[str, Document] = {}
        self.versions: dict[tuple[str, int], DocumentVersion] = {}

    def allocate_doc_id(self) -> str:
        self._seq += 1
        return format_doc_id(self._seq)

    def find_by_sha256(self, workspace_id: str, sha256: str) -> DocumentVersion | None:
        for version in self.versions.values():
            doc = self.documents.get(version.doc_id)
            if doc and doc.workspace_id == workspace_id and version.source_sha256 == sha256:
                return version
        return None

    def get(self, doc_id: str) -> Document | None:
        return self.documents.get(doc_id)

    def save(self, document: Document) -> None:
        self.documents[document.doc_id] = document

    def add_version(self, version: DocumentVersion) -> None:
        key = (version.doc_id, version.version)
        if key in self.versions:
            raise KeyError(f"versión duplicada {key}")
        self.versions[key] = version

    def update_version(self, version: DocumentVersion) -> None:
        self.versions[(version.doc_id, version.version)] = version

    def get_version(self, doc_id: str, version: int) -> DocumentVersion | None:
        return self.versions.get((doc_id, version))

    def list_by_workspace(self, workspace_id: str) -> list[Document]:
        return [d for d in self.documents.values() if d.workspace_id == workspace_id]


def _passes_filters(doc: IndexedDocument, query: SearchQuery) -> bool:
    if query.formats and doc.source_format not in query.formats:
        return False
    if query.classifications and doc.classification not in query.classifications:
        return False
    if query.published_after and doc.published_at < query.published_after:
        return False
    return not (query.published_before and doc.published_at >= query.published_before)


class InMemorySearchIndex:
    """Búsqueda ingenua por conteo de términos: suficiente para probar grafos, no para medir IR."""

    def __init__(self) -> None:
        self.documents: dict[tuple[str, str], IndexedDocument] = {}
        self.chunks: dict[tuple[str, str], list[Chunk]] = {}

    def publish(self, document: IndexedDocument, chunks: Sequence[Chunk]) -> None:
        key = (document.workspace_id, document.doc_id)
        self.documents[key] = document
        self.chunks[key] = list(chunks)

    def remove(self, workspace_id: str, doc_id: str) -> None:
        self.documents.pop((workspace_id, doc_id), None)
        self.chunks.pop((workspace_id, doc_id), None)

    def search(self, query: SearchQuery) -> list[SearchHit]:
        terms = [t.lower() for t in query.text.split() if t.strip()]
        hits: list[SearchHit] = []
        for (ws, doc_id), chunks in self.chunks.items():
            if ws != query.workspace_id or (query.doc_ids and doc_id not in query.doc_ids):
                continue
            doc = self.documents[(ws, doc_id)]
            if not _passes_filters(doc, query):
                continue
            for chunk in chunks:
                text = chunk.content.lower()
                matched = [t for t in terms if t in text]
                if not matched or (query.mode == "and" and len(matched) < len(terms)):
                    continue
                hits.append(
                    SearchHit(
                        chunk_id=chunk.chunk_id,
                        doc_id=doc_id,
                        title=doc.title,
                        heading_path=chunk.heading_path,
                        snippet=chunk.content[:200],
                        score=float(sum(text.count(t) for t in matched)),
                        locator=chunk.locator,
                        verification=doc.verification,
                        section_id=chunk.section_id,
                        original_name=doc.original_name,
                    )
                )
        return sorted(hits, key=lambda h: (-h.score, h.chunk_id))[: query.top_k]

    def get_chunks(self, workspace_id: str, chunk_ids: Sequence[str]) -> list[Chunk]:
        wanted = set(chunk_ids)
        return [
            c
            for (ws, _), chunks in self.chunks.items()
            if ws == workspace_id
            for c in chunks
            if c.chunk_id in wanted
        ]

    def get_section(self, workspace_id: str, doc_id: str, section_id: str) -> Section | None:
        parts = [
            c for c in self.chunks.get((workspace_id, doc_id), []) if c.section_id == section_id
        ]
        if not parts:
            return None
        pages = tuple(sorted({p for c in parts for p in c.locator.pages}))
        return Section(
            doc_id=doc_id,
            version=parts[0].version,
            section_id=section_id,
            heading_path=parts[0].heading_path,
            content="\n\n".join(c.content for c in parts),
            chunk_ids=tuple(c.chunk_id for c in parts),
            locator=Locator(LocatorKind.PAGES, pages=pages)
            if pages
            else Locator(LocatorKind.SECTION),
        )

    def list_documents(self, workspace_id: str) -> list[IndexedDocument]:
        return [d for (ws, _), d in sorted(self.documents.items()) if ws == workspace_id]

    def count_documents(self, workspace_id: str) -> int:
        return len(self.list_documents(workspace_id))

    def document_outline(self, workspace_id: str, doc_id: str) -> list[tuple[str, tuple[str, ...]]]:
        seen: dict[str, tuple[str, ...]] = {}
        for chunk in self.chunks.get((workspace_id, doc_id), []):
            seen.setdefault(chunk.section_id, chunk.heading_path)
        return list(seen.items())


class InMemoryRelationStore:
    def __init__(self) -> None:
        self.relations: dict[tuple[str, str], list[Relation]] = {}

    def replace_for(self, workspace_id: str, src_doc: str, relations: Sequence[Relation]) -> None:
        self.relations[(workspace_id, src_doc)] = list(relations)

    def related(self, workspace_id: str, doc_id: str) -> list[Relation]:
        return list(self.relations.get((workspace_id, doc_id), []))

    def backlinks(self, workspace_id: str, doc_id: str) -> list[Relation]:
        return [
            r
            for (ws, _), rels in self.relations.items()
            if ws == workspace_id
            for r in rels
            if r.dst_doc == doc_id
        ]

    def orphans(self, workspace_id: str) -> list[str]:
        sources = {src for (ws, src) in self.relations if ws == workspace_id}
        linked = {
            r.dst_doc
            for r in (x for k, v in self.relations.items() if k[0] == workspace_id for x in v)
        }
        connected = {s for s in sources if self.relations[(workspace_id, s)]} | linked
        return sorted(sources - connected)


class InMemoryEventPublisher:
    """Pub/sub con una cola por suscriptor; guarda el historial para las aserciones."""

    def __init__(self) -> None:
        self.history: list[JobEvent] = []
        self._subscribers: dict[str, list[asyncio.Queue[JobEvent]]] = defaultdict(list)

    async def publish(self, event: JobEvent) -> None:
        self.history.append(event)
        for queue in self._subscribers.get(event.job_id, []):
            await queue.put(event)

    async def subscribe(self, job_id: str) -> AsyncIterator[JobEvent]:
        queue: asyncio.Queue[JobEvent] = asyncio.Queue()
        self._subscribers[job_id].append(queue)
        try:
            while True:
                event = await queue.get()
                yield event
                if event.state.is_terminal or event.state.is_paused:
                    return
        finally:
            self._subscribers[job_id].remove(queue)


class InMemorySummaryIndex:
    """Capa de resúmenes (ADR-030) con búsqueda ingenua por conteo de términos."""

    def __init__(self) -> None:
        self.items: dict[tuple[str, str], list[SummaryHit]] = {}

    def publish_summaries(
        self, workspace_id: str, doc_id: str, version: int, summaries: Sequence[SummaryHit]
    ) -> None:
        self.items[(workspace_id, doc_id)] = list(summaries)

    def remove_summaries(self, workspace_id: str, doc_id: str) -> None:
        self.items.pop((workspace_id, doc_id), None)

    def search_summaries(self, query: SearchQuery) -> list[SummaryHit]:
        terms = [t.lower().strip("¿?¡!.,") for t in query.text.split() if len(t) > 3]
        scored: list[tuple[float, SummaryHit]] = []
        for (ws, _doc), hits in self.items.items():
            if ws != query.workspace_id:
                continue
            for hit in hits:
                score = float(sum(hit.text.lower().count(t) for t in terms))
                if score:
                    scored.append((score, replace(hit, score=score)))
        scored.sort(key=lambda s: (-s[0], s[1].doc_id, s[1].group_id))
        return [h for _s, h in scored[: query.top_k]]

    def document_summaries(self, workspace_id: str, doc_id: str) -> list[SummaryHit]:
        return list(self.items.get((workspace_id, doc_id), []))
