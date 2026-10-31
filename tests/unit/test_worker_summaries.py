"""Resúmenes con el worker ocioso (ADR-030): espera inactividad, cede ante trabajo, reintenta."""

from __future__ import annotations

import time
from typing import Any

from wiki_agentica.application.use_cases.summaries import SummaryInterruptedError
from wiki_agentica.application.worker import IngestionWorker


class _App:
    summaries_enabled = True

    def __init__(self, pending: list[str], error: BaseException | None = None) -> None:
        self.pending = pending
        self.error = error
        self.calls: list[tuple[str, Any]] = []

    def pending_summaries(self, _ws: str) -> list[str]:
        return list(self.pending)

    async def summarize(self, _ws: str, doc_id: str, *, should_stop: Any = None) -> None:
        self.calls.append((doc_id, should_stop))
        if self.error is not None:
            raise self.error
        self.pending.remove(doc_id)


def _worker(app: _App, idle: float = 60.0) -> IngestionWorker:
    worker = IngestionWorker(app, "default", summary_idle_s=idle)  # type: ignore[arg-type]
    worker._last_activity -= 3600  # lleva una hora sin trabajo
    return worker


async def test_summarizes_one_pending_document_when_idle() -> None:
    app = _App(["DOC-000001", "DOC-000002"])
    worker = _worker(app)
    await worker._summarize_idle()
    assert [c[0] for c in app.calls] == ["DOC-000001"]  # uno por ciclo
    should_stop = app.calls[0][1]
    assert should_stop() is False
    worker.notify()  # llega una ingesta: el resumen debe ceder entre pasajes
    assert should_stop() is True


async def test_waits_for_inactivity() -> None:
    app = _App(["DOC-000001"])
    worker = _worker(app)
    worker._last_activity = time.monotonic()  # acaba de procesar algo
    await worker._summarize_idle()
    assert app.calls == []


async def test_failure_backs_off_and_interruption_does_not() -> None:
    app = _App(["DOC-000001"], error=RuntimeError("OOM"))
    worker = _worker(app)
    await worker._summarize_idle()
    await worker._summarize_idle()  # en espera tras el error: no reintenta enseguida
    assert len(app.calls) == 1
    assert worker._summary_backoff["DOC-000001"][1] == worker.summary_retry_s

    interrupted = _App(["DOC-000002"], error=SummaryInterruptedError("llegó trabajo"))
    worker2 = _worker(interrupted)
    await worker2._summarize_idle()
    await worker2._summarize_idle()
    assert len(interrupted.calls) == 2  # sin penalización: vuelve a intentarlo
