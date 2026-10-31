"""Bus de eventos en proceso: una cola por suscriptor + oyentes síncronos opcionales (CLI, logs)."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator, Callable

from wiki_agentica.domain.models import JobEvent

Listener = Callable[[JobEvent], None]


class InProcessEventBus:
    """Implementa ``EventPublisher``."""

    def __init__(self, listeners: list[Listener] | None = None) -> None:
        self._listeners = list(listeners or [])
        self._subscribers: dict[str, list[asyncio.Queue[JobEvent]]] = defaultdict(list)

    def add_listener(self, listener: Listener) -> None:
        self._listeners.append(listener)

    async def publish(self, event: JobEvent) -> None:
        for listener in self._listeners:
            listener(event)
        for queue in list(self._subscribers.get(event.job_id, [])):
            queue.put_nowait(event)

    async def subscribe(self, job_id: str) -> AsyncIterator[JobEvent]:
        queue: asyncio.Queue[JobEvent] = asyncio.Queue()
        self._subscribers[job_id].append(queue)
        try:
            while True:
                event = await queue.get()
                yield event
                if event.state.is_terminal or event.state.is_paused:
                    return
        finally:
            self._subscribers[job_id].remove(queue)
            if not self._subscribers[job_id]:
                del self._subscribers[job_id]
