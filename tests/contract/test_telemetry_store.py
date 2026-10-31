"""Almacén local de trazas (F2-E2, ADR-020)."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from wiki_agentica.adapters.outbound.telemetry.sqlite_store import REDACTED, SqliteTelemetryStore
from wiki_agentica.application.ports.telemetry import Telemetry, TraceReader


def _event(**fields: object) -> dict[str, object]:
    return {
        "event": "llm.call",
        "v": 1,
        "ts": datetime.now(UTC).isoformat(),
        "status": "ok",
    } | fields


def test_satisfies_ports_and_round_trips_by_any_correlation_id(tmp_path: Path) -> None:
    store = SqliteTelemetryStore(tmp_path / "t.sqlite")
    assert isinstance(store, Telemetry) and isinstance(store, TraceReader)
    store.emit(_event(run_id="RUN-1", thread_id="THR-1", request_id="req12345", model="m"))
    store.emit(_event(event="chat.answer", run_id="RUN-1", chunks={"cited": ["c1"]}))
    store.flush()
    events = store.events_for("RUN-1")
    assert [e["event"] for e in events] == ["llm.call", "chat.answer"]
    assert events[0]["model"] == "m" and events[1]["chunks"] == {"cited": ["c1"]}
    assert store.events_for("THR-1") and store.events_for("req12345")
    assert store.recent_runs()[0]["run_id"] == "RUN-1"
    store.close()


def test_content_only_with_local_mode_and_secrets_always_redacted(tmp_path: Path) -> None:
    off = SqliteTelemetryStore(tmp_path / "off.sqlite", secrets=["s3cr3t-value"])
    off.emit(_event(run_id="R", content={"prompt": "texto"}, note="clave s3cr3t-value"))
    off.flush()
    (event,) = off.events_for("R")
    assert "content" not in event and event["note"] == f"clave {REDACTED}"
    off.close()
    local = SqliteTelemetryStore(tmp_path / "on.sqlite", content_mode="local")
    local.emit(
        _event(run_id="R", content={"prompt": "usa gsk_ABCDEFGHIJKLMNOP y Bearer abcdefghij"})
    )
    local.flush()
    (event,) = local.events_for("R")
    assert event["content"]["prompt"] == f"usa {REDACTED} y {REDACTED}"
    local.close()


def test_retention_drops_old_content_and_events(tmp_path: Path) -> None:
    path = tmp_path / "t.sqlite"
    store = SqliteTelemetryStore(path, content_mode="local")
    old = (datetime.now(UTC) - timedelta(days=10)).isoformat()
    ancient = (datetime.now(UTC) - timedelta(days=40)).isoformat()
    store.emit(_event(run_id="A", ts=old, content={"x": 1}))
    store.emit(_event(run_id="B", ts=ancient))
    store.emit(_event(run_id="C", content={"x": 2}))
    store.flush()
    store.prune()
    assert "content" not in store.events_for("A")[0]
    assert store.events_for("B") == []
    assert store.events_for("C")[0]["content"] == {"x": 2}
    store.close()


def test_full_queue_drops_instead_of_blocking(tmp_path: Path) -> None:
    store = SqliteTelemetryStore(tmp_path / "t.sqlite", max_queue=1)
    for _ in range(500):
        store.emit(_event(run_id="R"))
    assert store.dropped > 0
    store.close()


def test_storage_failure_has_no_functional_effect(tmp_path: Path) -> None:
    store = SqliteTelemetryStore(tmp_path / "t.sqlite")
    with sqlite3.connect(tmp_path / "t.sqlite") as conn:
        conn.execute("DROP TABLE events")
    store.emit(_event(run_id="R"))  # no lanza
    store.flush()
    assert store.failures >= 1
    store.close()
