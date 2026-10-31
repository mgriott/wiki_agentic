"""Puerto de volcados de depuración del chat (T1, ADR-018): solo local, con retención."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class TraceSink(Protocol):
    def write(self, name: str, events: Sequence[Mapping[str, Any]]) -> str:
        """Guarda los eventos de una ejecución y devuelve dónde quedaron. Aplica la retención."""
        ...
