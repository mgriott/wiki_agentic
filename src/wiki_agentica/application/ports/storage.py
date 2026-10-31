"""Almacenamiento del corpus en disco y de los metadatos YAML (§14, §15.1).

Todas las rutas que circulan por la aplicación son relativas a la raíz de datos.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class PageWriteResult:
    """Resultado de regenerar la página Obsidian de un documento (F2-E3)."""

    written: bool
    user_properties: dict[str, Any] = field(default_factory=dict)
    restored_keys: tuple[str, ...] = ()  # claves del sistema editadas a mano y restauradas
    warnings: tuple[str, ...] = ()
    skipped_reason: str | None = None


@runtime_checkable
class CorpusStore(Protocol):
    def resolve(self, relative_path: str) -> Path:
        """Ruta absoluta de una ruta relativa a la raíz de datos."""
        ...

    def stage_upload(self, workspace_id: str, job_id: str, filename: str, data: bytes) -> str:
        """Guarda la subida en ``staging/<JOB>/`` con nombre saneado; devuelve la ruta."""
        ...

    def sha256(self, relative_path: str) -> str: ...

    def exists(self, relative_path: str) -> bool: ...

    def write_staging(self, workspace_id: str, job_id: str, name: str, data: bytes) -> str:
        """Archivo de trabajo del grafo en ``staging/<JOB>/`` (el estado solo guarda la ruta)."""
        ...

    def read_text(self, relative_path: str) -> str: ...

    def write_markdown(self, workspace_id: str, doc_id: str, content: str) -> str:
        """Escribe el cuerpo de ``knowledge/<DOC>.md`` de forma atómica. Si la página ya tenía
        envoltorio Obsidian, lo conserva (claves del usuario incluidas) y reemplaza el cuerpo."""
        ...

    def read_markdown(self, workspace_id: str, doc_id: str) -> str: ...

    def read_body(self, relative_path: str) -> str:
        """Cuerpo canónico de una página (sin front matter ni bloques ``wiki:*``)."""
        ...

    def body_sha256(self, relative_path: str) -> str:
        """SHA-256 del cuerpo canónico: es el ``content.sha256`` de los metadatos."""
        ...

    def write_page(
        self,
        workspace_id: str,
        doc_id: str,
        system: Mapping[str, Any],
        header: str,
        related: str | None,
        expected_body_sha256: str,
    ) -> PageWriteResult:
        """Regenera front matter y bloques generados de ``knowledge/<DOC>.md`` sin tocar el cuerpo.
        No escribe si el cuerpo actual no tiene el hash esperado (edición manual)."""
        ...

    def write_snapshot(self, workspace_id: str, doc_id: str, version: int, body: str) -> str:
        """Guarda el cuerpo publicado de una versión (``artifacts/<DOC>/v<N>.published.md``):
        es la base para comparar una edición manual posterior (F2-E4)."""
        ...

    def read_snapshot(self, workspace_id: str, doc_id: str, version: int) -> str | None: ...

    def write_summaries(
        self,
        workspace_id: str,
        doc_id: str,
        version: int,
        summaries: Mapping[str, Any],
        *,
        partial: bool = False,
    ) -> str:
        """Resúmenes generados de una versión (``artifacts/<DOC>/v<N>.summaries.json``, ADR-030):
        derivados pero costosos, así que ``reindex`` los reutiliza en vez de regenerarlos. Con
        ``partial``, el avance en curso (``….partial.json``) para retomar tras un corte."""
        ...

    def read_summaries(
        self, workspace_id: str, doc_id: str, version: int, *, partial: bool = False
    ) -> dict[str, Any] | None: ...

    def discard_partial_summaries(self, workspace_id: str, doc_id: str, version: int) -> None: ...

    def list_notes(self, workspace_id: str) -> list[str]:
        """Notas humanas (``notes/**/*.md``), como rutas relativas al workspace."""
        ...

    def write_artifact(
        self, workspace_id: str, doc_id: str, sha12: str, artifact: Mapping[str, Any]
    ) -> str:
        """Escribe ``artifacts/<DOC>/<sha12>.docling.json``."""
        ...

    def read_artifact(self, relative_path: str) -> dict[str, Any]: ...

    def commit_source(
        self, workspace_id: str, doc_id: str, staging_path: str, original_name: str, sha12: str
    ) -> str:
        """Copia el original a ``sources/<DOC>/<sha12>__<nombre>`` sin modificarlo."""
        ...

    def quarantine(
        self,
        workspace_id: str,
        doc_id: str,
        sha12: str,
        staging_path: str,
        report: Mapping[str, Any],
    ) -> str: ...

    def write_report(
        self, workspace_id: str, doc_id: str, job_id: str, report: Mapping[str, Any]
    ) -> str: ...

    def write_index_page(self, workspace_id: str, content: str) -> str:
        """Regenera ``index.md`` del workspace."""
        ...

    def discard_staging(self, workspace_id: str, job_id: str) -> None: ...


@dataclass(frozen=True, slots=True)
class MetadataEntry:
    """Un archivo de metadatos tal como está en disco: legible (``data``) o no (``error``)."""

    name: str  # nombre del archivo, p. ej. ``DOC-000001.yaml``
    data: dict[str, Any] | None
    error: str | None = None


@runtime_checkable
class MetadataStore(Protocol):
    def write(self, workspace_id: str, doc_id: str, metadata: Mapping[str, Any]) -> str:
        """Escritura atómica (temporal + rename) de ``metadata/<DOC>.yaml``."""
        ...

    def read(self, workspace_id: str, doc_id: str) -> dict[str, Any] | None: ...

    def list_all(self, workspace_id: str) -> list[dict[str, Any]]:
        """Metadatos legibles de ``DOC-*.yaml``; los ilegibles se omiten (ver ``scan``)."""
        ...

    def scan(self, workspace_id: str) -> list[MetadataEntry]:
        """Todos los ``*.yaml`` de la carpeta, sin lanzar por un YAML inválido (validador)."""
        ...
