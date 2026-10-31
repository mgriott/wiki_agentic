"""Metadatos YAML *sidecar* (ADR-007, §14) con escritura atómica."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml

from wiki_agentica.adapters.outbound.filesystem.corpus import atomic_write_bytes, sanitize_filename
from wiki_agentica.application.ports.storage import MetadataEntry


class YamlMetadataStore:
    """Implementa ``MetadataStore``."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def _rel(self, workspace_id: str, doc_id: str) -> str:
        return f"workspaces/{sanitize_filename(workspace_id)}/metadata/{doc_id}.yaml"

    def write(self, workspace_id: str, doc_id: str, metadata: Mapping[str, Any]) -> str:
        rel = self._rel(workspace_id, doc_id)
        text = yaml.safe_dump(dict(metadata), sort_keys=False, allow_unicode=True, width=100)
        atomic_write_bytes(self.root / rel, text.encode("utf-8"))
        return rel

    def read(self, workspace_id: str, doc_id: str) -> dict[str, Any] | None:
        path = self.root / self._rel(workspace_id, doc_id)
        if not path.exists():
            return None
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None

    def list_all(self, workspace_id: str) -> list[dict[str, Any]]:
        return [
            entry.data
            for entry in self.scan(workspace_id)
            if entry.data is not None and entry.name.startswith("DOC-")
        ]

    def scan(self, workspace_id: str) -> list[MetadataEntry]:
        folder = self.root / "workspaces" / sanitize_filename(workspace_id) / "metadata"
        entries: list[MetadataEntry] = []
        for path in sorted(folder.glob("*.yaml")):
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
            except (yaml.YAMLError, UnicodeDecodeError) as exc:
                first = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
                entries.append(MetadataEntry(path.name, None, f"YAML ilegible: {first}"))
                continue
            if not isinstance(data, dict):
                kind = type(data).__name__
                entries.append(MetadataEntry(path.name, None, f"YAML no es un mapa ({kind})"))
                continue
            entries.append(MetadataEntry(path.name, data))
        return entries
