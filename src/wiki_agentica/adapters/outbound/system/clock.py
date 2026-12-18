"""Reloj del sistema e identificadores ULID (sin dependencias externas)."""

from __future__ import annotations

import secrets
import time
from datetime import UTC, datetime

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC).astimezone()


def new_ulid(timestamp_ms: int | None = None) -> str:
    """ULID: 48 bits de tiempo + 80 bits aleatorios, Crockford base32, 26 caracteres."""
    ts = int(time.time() * 1000) if timestamp_ms is None else timestamp_ms
    value = (ts << 80) | secrets.randbits(80)
    chars = []
    for _ in range(26):
        chars.append(_CROCKFORD[value & 0x1F])
        value >>= 5
    return "".join(reversed(chars))


class UlidGenerator:
    def new_job_id(self) -> str:
        return f"JOB-{new_ulid()}"

    def new_thread_id(self) -> str:
        return f"THR-{new_ulid()}"

    def new_id(self, prefix: str) -> str:
        return f"{prefix}-{new_ulid()}"
