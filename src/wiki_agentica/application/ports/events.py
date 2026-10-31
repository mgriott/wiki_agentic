"""Bus de eventos de progreso (alimenta SSE y auditoría)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol, runtime_checkable

from wiki_agentica.domain.models import JobEvent


@runtime_checkable
class EventPublisher(Protocol):
    async def publish(self, event: JobEvent) -> None: ...

    def subscribe(self, job_id: str) -> AsyncIterator[JobEvent]:
        """Flujo de eventos de un trabajo; termina al llegar a un estado terminal."""
        ...
