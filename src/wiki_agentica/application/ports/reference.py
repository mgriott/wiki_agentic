"""Extractor independiente de texto para validar fidelidad (§12, §13.2)."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from wiki_agentica.domain.models import ReferenceText, ReferenceUnit
from wiki_agentica.domain.states import SourceFormat

__all__ = ["ReferenceExtractor", "ReferenceText", "ReferenceUnit"]


@runtime_checkable
class ReferenceExtractor(Protocol):
    def supports(self, source_format: SourceFormat) -> bool: ...

    def extract(self, path: Path, source_format: SourceFormat) -> ReferenceText | None:
        """``None`` si no hay referencia útil (imagen, escaneado) → "no verificable"."""
        ...
