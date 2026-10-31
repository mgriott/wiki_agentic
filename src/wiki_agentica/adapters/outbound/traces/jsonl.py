"""Volcados de depuración en ``data/traces/*.jsonl`` con retención por antigüedad (ADR-018).

Contienen el contexto completo enviado al LLM (texto de documentos y preguntas): nunca salen
del equipo y se borran pasados ``retention_days``.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from wiki_agentica.application.ports import Clock

_UNSAFE = re.compile(r"[^A-Za-z0-9_.-]+")


class JsonlTraceStore:
    """Implementa ``TraceSink``."""

    def __init__(self, directory: Path, clock: Clock, retention_days: int = 7) -> None:
        self.directory = directory
        self.clock = clock
        self.retention_days = retention_days

    def write(self, name: str, events: Sequence[Mapping[str, Any]]) -> str:
        self.directory.mkdir(parents=True, exist_ok=True)
        self.prune()
        stamp = self.clock.now().strftime("%Y%m%dT%H%M%S")
        path = self.directory / f"{stamp}__{_UNSAFE.sub('_', name)[:80]}.jsonl"
        with path.open("w", encoding="utf-8") as fh:
            for event in events:
                fh.write(json.dumps(event, ensure_ascii=False, default=_default) + "\n")
        return str(path)

    def prune(self) -> int:
        """Borra los volcados más viejos que la retención; devuelve cuántos eliminó."""
        if not self.directory.is_dir():
            return 0
        limit = time.time() - self.retention_days * 86400
        removed = 0
        for path in self.directory.glob("*.jsonl"):
            if path.stat().st_mtime < limit:
                path.unlink(missing_ok=True)
                removed += 1
        return removed


def _default(value: object) -> str:
    return value.isoformat() if isinstance(value, datetime) else str(value)
