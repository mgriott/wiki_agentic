"""Almacén local de trazas en ``data/db/telemetry.sqlite`` (F2-E2, ADR-020).

* **No bloquea:** ``emit`` encola y un hilo propio escribe en lotes; con la cola llena se descarta y
  se cuenta (``dropped``). Un fallo del almacén no afecta al chat ni a la ingesta.
* **Privacidad:** con ``content_mode="off"`` (por defecto) el campo ``content`` se descarta antes de
  encolar; con ``"local"`` se guarda y se borra pasados ``content_retention_days``. Los secretos se
  redactan siempre.
* Separado del índice y del registro (ADR-005): se puede borrar sin consecuencias.
"""

from __future__ import annotations

import contextlib
import json
import queue
import re
import sqlite3
import threading
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

ContentMode = Literal["off", "local"]
COLUMNS = (
    "ts", "event", "v", "status", "run_id", "thread_id", "request_id", "trace_id", "job_id",
    "workspace_id", "doc_id", "component", "duration_ms", "error_code",
)  # fmt: skip
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    {", ".join(f"{c} {'REAL' if c == 'duration_ms' else 'TEXT'}" for c in COLUMNS)},
    data TEXT NOT NULL,
    content TEXT
);
CREATE INDEX IF NOT EXISTS ix_events_run ON events(run_id, id);
CREATE INDEX IF NOT EXISTS ix_events_thread ON events(thread_id, id);
CREATE INDEX IF NOT EXISTS ix_events_job ON events(job_id, id);
CREATE INDEX IF NOT EXISTS ix_events_request ON events(request_id, id);
CREATE INDEX IF NOT EXISTS ix_events_ts ON events(ts);
"""
_SECRET_PATTERNS = (
    re.compile(r"gsk_[A-Za-z0-9]{10,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{8,}"),
)
REDACTED = "«redactado»"
_STOP = object()


class SqliteTelemetryStore:
    """Implementa ``Telemetry`` y ``TraceReader``."""

    def __init__(
        self,
        path: Path,
        *,
        content_mode: ContentMode = "off",
        content_retention_days: int = 7,
        event_retention_days: int = 30,
        secrets: Iterable[str] = (),
        max_queue: int = 10_000,
    ) -> None:
        self.path = path
        self.content_mode = content_mode
        self.content_retention_days = content_retention_days
        self.event_retention_days = event_retention_days
        self.secrets = tuple(s for s in secrets if s and len(s) >= 6)
        self.dropped = 0
        self.failures = 0
        self._queue: queue.Queue[Any] = queue.Queue(maxsize=max_queue)
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)
        self.prune()
        self._thread = threading.Thread(target=self._writer, name="telemetry", daemon=True)
        self._thread.start()

    # -------------------------------------------------------------- escritura

    def emit(self, event: Mapping[str, Any]) -> None:
        record = dict(event)
        if self.content_mode != "local":
            record.pop("content", None)
        try:
            self._queue.put_nowait(self._redact(record))
        except queue.Full:
            self.dropped += 1

    def flush(self, timeout: float = 5.0) -> None:
        """Espera a que se escriba lo encolado (pruebas y apagado ordenado)."""
        done = threading.Event()
        try:
            self._queue.put(done, timeout=timeout)
        except queue.Full:
            return
        done.wait(timeout)

    def close(self) -> None:
        with contextlib.suppress(queue.Full):
            self._queue.put(_STOP, timeout=1)
        self._thread.join(timeout=5)

    def prune(self) -> None:
        now = datetime.now(UTC)
        content_limit = (now - timedelta(days=self.content_retention_days)).isoformat()
        event_limit = (now - timedelta(days=self.event_retention_days)).isoformat()
        try:
            with self._connect() as conn:
                conn.execute(
                    "UPDATE events SET content=NULL WHERE content IS NOT NULL AND ts < ?",
                    (content_limit,),
                )
                if self.content_mode != "local":
                    conn.execute("UPDATE events SET content=NULL WHERE content IS NOT NULL")
                conn.execute("DELETE FROM events WHERE ts < ?", (event_limit,))
        except sqlite3.Error:
            self.failures += 1

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=5)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.row_factory = sqlite3.Row
        return conn

    def _writer(self) -> None:
        conn = self._connect()
        while True:
            item = self._queue.get()
            batch = [item]
            while len(batch) < 500:
                try:
                    batch.append(self._queue.get_nowait())
                except queue.Empty:
                    break
            rows = [self._row(r) for r in batch if isinstance(r, dict)]
            if rows:
                try:
                    with conn:
                        conn.executemany(
                            f"INSERT INTO events({', '.join(COLUMNS)}, data, content) "
                            f"VALUES ({', '.join('?' * (len(COLUMNS) + 2))})",
                            rows,
                        )
                except sqlite3.Error:
                    self.failures += 1
            for marker in batch:
                if isinstance(marker, threading.Event):
                    marker.set()
            if any(marker is _STOP for marker in batch):
                conn.close()
                return

    @staticmethod
    def _row(record: dict[str, Any]) -> tuple[Any, ...]:
        content = record.pop("content", None)
        fixed = tuple(record.pop(c, None) for c in COLUMNS)
        return (
            *fixed,
            json.dumps(record, ensure_ascii=False, default=str),
            json.dumps(content, ensure_ascii=False, default=str) if content is not None else None,
        )

    def _redact(self, value: Any) -> Any:
        if isinstance(value, str):
            for secret in self.secrets:
                value = value.replace(secret, REDACTED)
            for pattern in _SECRET_PATTERNS:
                value = pattern.sub(REDACTED, value)
            return value
        if isinstance(value, Mapping):
            return {k: self._redact(v) for k, v in value.items()}
        if isinstance(value, list | tuple):
            return [self._redact(v) for v in value]
        return value

    # -------------------------------------------------------------- lectura

    def events_for(self, key: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM events WHERE run_id=? OR thread_id=? OR job_id=? OR request_id=? "
                "ORDER BY id",
                (key, key, key, key),
            ).fetchall()
        return [_event(r) for r in rows]

    def recent_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM events WHERE event='chat.answer' ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [_event(r) for r in rows]


def _event(row: sqlite3.Row) -> dict[str, Any]:
    out = {c: row[c] for c in COLUMNS if row[c] is not None}
    out |= json.loads(row["data"])
    if row["content"] is not None:
        out["content"] = json.loads(row["content"])
    return out
