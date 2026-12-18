"""Puertos de sistema: reloj e identificadores (inyectables para pruebas deterministas)."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable


@runtime_checkable
class Clock(Protocol):
    def now(self) -> datetime:
        """Hora actual con zona horaria."""
        ...


@runtime_checkable
class IdGenerator(Protocol):
    def new_job_id(self) -> str:
        """``JOB-<ULID>``."""
        ...

    def new_thread_id(self) -> str:
        """Identificador de conversación del chat."""
        ...

    def new_id(self, prefix: str) -> str:
        """``<PREFIJO>-<ULID>`` para entidades menores (proyectos, políticas, notas)."""
        ...
