"""Registro transaccional: workspaces, documentos, versiones, trabajos y eventos."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from wiki_agentica.domain.models import (
    Document,
    DocumentVersion,
    IngestionJob,
    JobEvent,
    Workspace,
)


@runtime_checkable
class WorkspaceRepository(Protocol):
    def get(self, workspace_id: str) -> Workspace | None: ...

    def add(self, workspace: Workspace) -> None: ...

    def list(self) -> list[Workspace]: ...


@runtime_checkable
class JobRepository(Protocol):
    def add(self, job: IngestionJob) -> None: ...

    def get(self, job_id: str) -> IngestionJob | None: ...

    def update(self, job: IngestionJob) -> None: ...

    def list_by_workspace(self, workspace_id: str, limit: int = 50) -> list[IngestionJob]: ...

    def list_pending(self, workspace_id: str) -> list[IngestionJob]:
        """No terminales ni en pausa, por orden de llegada (cola persistida, §11.1)."""
        ...

    def find_by_sha256(self, workspace_id: str, sha256: str) -> list[IngestionJob]:
        """Trabajos cuyo original tiene ese hash, del más reciente al más antiguo."""
        ...

    def append_event(self, event: JobEvent) -> None: ...

    def list_events(self, job_id: str) -> list[JobEvent]: ...


@runtime_checkable
class DocumentRepository(Protocol):
    def allocate_doc_id(self) -> str:
        """Siguiente ``DOC-000001`` único global."""
        ...

    def find_by_sha256(self, workspace_id: str, sha256: str) -> DocumentVersion | None:
        """Deduplicación por hash dentro del workspace (ADR-011)."""
        ...

    def get(self, doc_id: str) -> Document | None: ...

    def save(self, document: Document) -> None: ...

    def add_version(self, version: DocumentVersion) -> None: ...

    def update_version(self, version: DocumentVersion) -> None: ...

    def get_version(self, doc_id: str, version: int) -> DocumentVersion | None: ...

    def list_by_workspace(self, workspace_id: str) -> list[Document]: ...
