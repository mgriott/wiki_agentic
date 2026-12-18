"""Reloj e identificadores deterministas."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta


class FakeClock:
    def __init__(self, start: datetime | None = None, step: timedelta = timedelta(seconds=1)):
        self._now = start or datetime(2026, 10, 15, 12, 0, tzinfo=UTC)
        self._step = step

    def now(self) -> datetime:
        current = self._now
        self._now += self._step
        return current


class SequentialIds:
    _ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"

    def __init__(self) -> None:
        self._n = 0

    def _next(self) -> str:
        self._n += 1
        value, out = self._n, []
        for _ in range(26):
            out.append(self._ALPHABET[value % 32])
            value //= 32
        return "".join(reversed(out))

    def new_job_id(self) -> str:
        return f"JOB-{self._next()}"

    def new_thread_id(self) -> str:
        return f"THR-{self._next()}"

    def new_id(self, prefix: str) -> str:
        return f"{prefix}-{self._next()}"
