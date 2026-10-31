"""Puerto de telemetría (F2-E2, contrato v1 en ``docs/observabilidad/contrato.md``, ADR-019)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class Telemetry(Protocol):
    def emit(self, event: Mapping[str, Any]) -> None:
        """Registra un evento del contrato. Nunca bloquea ni lanza: si falla, descarta."""
        ...


class NullTelemetry:
    """Implementa ``Telemetry`` sin hacer nada (pruebas, o telemetría desactivada)."""

    def emit(self, event: Mapping[str, Any]) -> None:
        return None


@runtime_checkable
class TraceReader(Protocol):
    def events_for(self, key: str) -> list[dict[str, Any]]:
        """Eventos de una ejecución por ``run_id``, ``thread_id``, ``job_id`` o ``request_id``."""
        ...

    def recent_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        """Ejecuciones recientes del chat, con su resumen (``chat.answer``)."""
        ...
