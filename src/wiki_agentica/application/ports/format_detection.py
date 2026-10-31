"""Detección de formato por firma de bytes (§12): la extensión es solo una pista."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

from wiki_agentica.domain.states import SourceFormat


@dataclass(frozen=True, slots=True)
class DetectedFormat:
    format: SourceFormat
    mime: str
    method: str  # "signature" | "ooxml-manifest" | "text-heuristic" | "extension-hint"


@runtime_checkable
class FormatDetector(Protocol):
    def detect(self, path: Path, *, name_hint: str | None = None) -> DetectedFormat | None:
        """``None`` si no se reconoce el contenido."""
        ...
