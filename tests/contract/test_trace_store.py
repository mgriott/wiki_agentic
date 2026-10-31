from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path

from wiki_agentica.adapters.outbound.traces.jsonl import JsonlTraceStore
from wiki_agentica.application.ports import TraceSink


class _Clock:
    def now(self) -> datetime:
        return datetime(2026, 10, 19, 12, 30, tzinfo=UTC)


def test_writes_jsonl_and_satisfies_port(tmp_path: Path) -> None:
    store = JsonlTraceStore(tmp_path / "traces", _Clock())
    assert isinstance(store, TraceSink)
    path = Path(store.write("THR/../x", [{"type": "a", "at": _Clock().now()}, {"type": "b"}]))
    assert path.parent == tmp_path / "traces" and path.name == "20261019T123000__THR_.._x.jsonl"
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    assert lines == [{"type": "a", "at": "2026-10-19T12:30:00+00:00"}, {"type": "b"}]


def test_prunes_dumps_older_than_retention(tmp_path: Path) -> None:
    store = JsonlTraceStore(tmp_path, _Clock(), retention_days=7)
    old, recent = tmp_path / "old.jsonl", tmp_path / "recent.jsonl"
    for path in (old, recent):
        path.write_text("{}\n")
    eight_days = time.time() - 8 * 86400
    os.utime(old, (eight_days, eight_days))
    assert store.prune() == 1
    assert not old.exists() and recent.exists()
