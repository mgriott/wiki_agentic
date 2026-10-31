"""Contexto compartido por las rutas HTTP (lo construye ``bootstrap`` en el *lifespan*)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from fastapi import HTTPException, Request

from wiki_agentica.application.diagnostics import CheckResult
from wiki_agentica.application.services import WikiApp
from wiki_agentica.application.worker import IngestionWorker


@dataclass
class HttpContext:
    wiki: WikiApp
    run_health: Callable[[], list[CheckResult]]
    workers: dict[str, IngestionWorker] = field(default_factory=dict)
    vault_sync_interval_s: float | None = None  # F2-E4: búsqueda periódica de ediciones
    summary_idle_s: float | None = None  # ADR-030: resumir pendientes con el worker ocioso

    def worker(self, workspace_id: str) -> IngestionWorker:
        if not self.wiki.workspace_exists(workspace_id):
            raise HTTPException(404, f"No existe el workspace {workspace_id!r}")
        worker = self.workers.get(workspace_id)
        if worker is None:
            worker = IngestionWorker(
                self.wiki,
                workspace_id,
                sync_interval_s=self.vault_sync_interval_s,
                summary_idle_s=self.summary_idle_s,
            )
            worker.start()
            self.workers[workspace_id] = worker
        return worker

    async def stop(self) -> None:
        for worker in self.workers.values():
            await worker.stop()


def get_ctx(request: Request) -> HttpContext:
    ctx = getattr(request.app.state, "ctx", None)
    if not isinstance(ctx, HttpContext):
        raise HTTPException(503, "La aplicación aún no está lista")
    return ctx
