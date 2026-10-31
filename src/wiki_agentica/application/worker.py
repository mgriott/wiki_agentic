"""Worker de ingesta: una tarea asyncio por workspace, documentos **uno a uno** (ADR-008).

* La cola es el propio registro (trabajos no terminales ni en pausa, por orden de llegada): una
  caída del proceso no pierde trabajos y al arrancar se reanudan desde su último checkpoint.
* Revisiones y reintentos también se encolan aquí: un único escritor por workspace.
* Un documento en revisión (``NEEDS_REVIEW``) no bloquea la cola: su hilo queda interrumpido.
* Con el worker ocioso, genera los resúmenes pendientes (ADR-030) de a un documento; si llega un
  trabajo se interrumpe entre pasajes y el documento queda pendiente. Un error nunca lo detiene.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import structlog

from wiki_agentica.application.ingestion.runner import RunOutcome
from wiki_agentica.application.services import WikiApp
from wiki_agentica.application.use_cases.summaries import SummaryInterruptedError
from wiki_agentica.domain.states import ReviewDecision

log = structlog.get_logger(__name__)

Command = Callable[[], Awaitable[RunOutcome]]


@dataclass
class IngestionWorker:
    app: WikiApp
    workspace_id: str
    _wakeup: asyncio.Event = field(default_factory=asyncio.Event)
    _idle: asyncio.Event = field(default_factory=asyncio.Event)
    _commands: asyncio.Queue[tuple[Command, asyncio.Future[RunOutcome]]] = field(
        default_factory=asyncio.Queue
    )
    _task: asyncio.Task[None] | None = None
    current_job: str | None = None
    processed: int = 0
    # Cada cuántos segundos buscar ediciones manuales en la bóveda (F2-E4); None = nunca.
    sync_interval_s: float | None = None
    # Segundos sin trabajo antes de resumir pendientes (ADR-030); None/0 = nunca automático.
    summary_idle_s: float | None = None
    summary_retry_s: float = 600.0  # espera tras un error; se duplica hasta 6 h
    _last_activity: float = field(default_factory=time.monotonic)
    _summary_backoff: dict[str, tuple[float, float]] = field(default_factory=dict)
    current_summary: str | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    @property
    def queue_size(self) -> int:
        return len(self.app.deps.jobs.list_pending(self.workspace_id)) + self._commands.qsize()

    def start(self) -> None:
        if not self.running:
            self.notify()  # procesar lo pendiente al arrancar (reanudación)
            self._task = asyncio.create_task(self._loop(), name=f"ingest:{self.workspace_id}")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    def notify(self) -> None:
        """Hay un trabajo nuevo en la cola persistida."""
        self._idle.clear()
        self._wakeup.set()

    async def review(
        self, job_id: str, decision: ReviewDecision, reviewer: str, notes: str = ""
    ) -> RunOutcome:
        return await self._submit(lambda: self.app.review(job_id, decision, reviewer, notes))

    async def retry(self, job_id: str) -> RunOutcome:
        return await self._submit(lambda: self.app.retry(job_id))

    async def _submit(self, command: Command) -> RunOutcome:
        future: asyncio.Future[RunOutcome] = asyncio.get_running_loop().create_future()
        await self._commands.put((command, future))
        self.notify()
        return await future

    async def drain(self) -> None:
        """Espera a que la cola quede vacía (útil en pruebas y apagado ordenado)."""
        await self._idle.wait()

    async def _sync(self) -> None:
        try:
            report = await self.app.sync_edits(self.workspace_id)
        except Exception:  # la reconciliación nunca tumba al worker
            log.exception("vault.sync_failed", workspace_id=self.workspace_id)
            return
        if report.enqueued or report.scan.source_alerts:
            log.info(
                "vault.sync",
                workspace_id=self.workspace_id,
                enqueued=list(report.enqueued),
                alerts=list(report.scan.source_alerts),
            )

    @property
    def _summaries_on(self) -> bool:
        return bool(self.summary_idle_s) and self.app.summaries_enabled

    async def _wait(self) -> None:
        intervals = [i for i in (self.sync_interval_s, 30.0 if self._summaries_on else None) if i]
        if not intervals:
            await self._wakeup.wait()
            return
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._wakeup.wait(), min(intervals))
        if not self._wakeup.is_set() and self.sync_interval_s:
            await self._sync()  # sin trabajo nuevo: mirar si hubo ediciones en la bóveda
        if not self._wakeup.is_set() and self._summaries_on:
            await self._summarize_idle()

    async def _summarize_idle(self) -> None:
        """Un documento pendiente por vez, solo tras ``summary_idle_s`` sin trabajo."""
        assert self.summary_idle_s
        now = time.monotonic()
        if now - self._last_activity < self.summary_idle_s:
            return
        try:
            pending = self.app.pending_summaries(self.workspace_id)
        except Exception:
            log.exception("summaries.scan_failed", workspace_id=self.workspace_id)
            return
        ready = [d for d in pending if self._summary_backoff.get(d, (0.0, 0.0))[0] <= now]
        if not ready:
            return
        doc_id = ready[0]
        self.current_summary = doc_id
        started = time.monotonic()
        try:
            await self.app.summarize(self.workspace_id, doc_id, should_stop=self._wakeup.is_set)
            self._summary_backoff.pop(doc_id, None)
            log.info("summaries.done", doc_id=doc_id, seconds=round(time.monotonic() - started))
        except SummaryInterruptedError:
            log.info("summaries.interrupted", doc_id=doc_id)  # sigue pendiente, sin penalizar
        except Exception as exc:  # OOM, timeout, modelo caído: reintentar más tarde
            delay = min(
                self._summary_backoff.get(doc_id, (0.0, self.summary_retry_s / 2))[1] * 2, 21600.0
            )
            self._summary_backoff[doc_id] = (time.monotonic() + delay, delay)
            log.warning("summaries.failed", doc_id=doc_id, error=str(exc), retry_in_s=delay)
        finally:
            self.current_summary = None

    async def _loop(self) -> None:
        if self.sync_interval_s:
            await self._sync()  # reconciliación al arrancar (ediciones con el servidor apagado)
        while True:
            await self._wait()
            self._wakeup.clear()
            while True:
                if not self._commands.empty():
                    command, future = self._commands.get_nowait()
                    await self._run_command(command, future)
                    continue
                pending = self.app.deps.jobs.list_pending(self.workspace_id)
                if not pending:
                    if not self._wakeup.is_set():
                        self._idle.set()
                    break
                await self._process(pending[0].job_id)

    async def _process(self, job_id: str) -> None:
        self._last_activity = time.monotonic()
        self.current_job = job_id
        try:
            outcome = await self.app.resume_job(job_id)
            self.processed += 1
            log.info("ingest.done", job_id=job_id, state=outcome.state.value)
        except Exception:  # el runner ya marca FAILED; esto es la última red de seguridad
            log.exception("ingest.crash", job_id=job_id)
        finally:
            self.current_job = None

    async def _run_command(self, command: Command, future: asyncio.Future[RunOutcome]) -> None:
        try:
            future.set_result(await command())
        except Exception as exc:
            future.set_exception(exc)
