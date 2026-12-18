"""Fábrica de la aplicación FastAPI (prefijo ``/api/v1``)."""

from __future__ import annotations

import re
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles

from wiki_agentica import __version__
from wiki_agentica.adapters.inbound.http.context import HttpContext
from wiki_agentica.adapters.inbound.http.routers import chat, documents, ingestion, projects
from wiki_agentica.application import telemetry
from wiki_agentica.application.diagnostics import CheckResult, overall_status

ContextFactory = Callable[[], AbstractAsyncContextManager[HttpContext]]
_REQUEST_ID_RE = re.compile(r"[A-Za-z0-9._\-]{8,64}")


class SpaStaticFiles(StaticFiles):
    """``index.html`` sin caché (apunta a assets con hash); los assets sí se cachean."""

    def file_response(
        self, full_path: Any, stat_result: Any, scope: Any, status_code: int = 200
    ) -> Any:
        response = super().file_response(full_path, stat_result, scope, status_code)
        if str(full_path).endswith(".html"):
            response.headers["Cache-Control"] = "no-cache"
        else:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


def create_http_app(
    run_health: Callable[[], list[CheckResult]],
    context_factory: ContextFactory | None = None,
    frontend_dist: Path | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if context_factory is None:
            yield
            return
        async with context_factory() as ctx:
            app.state.ctx = ctx
            try:
                yield
            finally:
                await ctx.stop()

    app = FastAPI(title="Wiki Agéntica", version=__version__, lifespan=lifespan)

    @app.middleware("http")
    async def request_id_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Correlación HTTP (F2-E2): ``X-Request-ID`` entrante o generado, y ``http.request``."""
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if _REQUEST_ID_RE.fullmatch(incoming) else uuid.uuid4().hex
        request.state.request_id = request_id
        with telemetry.bind(request_id=request_id):
            started = time.perf_counter()
            status_code = 500
            try:
                response = await call_next(request)
                status_code = response.status_code
            finally:
                route = request.scope.get("route")
                telemetry.emit(
                    "http.request",
                    status="ok" if status_code < 500 else "infra_error",
                    duration_ms=(time.perf_counter() - started) * 1000,
                    component="http",
                    method=request.method,
                    route=getattr(route, "path", "static"),
                    status_code=status_code,
                )
        response.headers["X-Request-ID"] = request_id
        return response

    app.include_router(ingestion.router, prefix="/api/v1")
    app.include_router(documents.router, prefix="/api/v1")
    app.include_router(chat.router, prefix="/api/v1")
    app.include_router(projects.router, prefix="/api/v1")

    @app.get("/health")
    def health(request: Request) -> dict[str, Any]:
        results = run_health()
        ctx = getattr(request.app.state, "ctx", None)
        workers = {}
        if isinstance(ctx, HttpContext):
            workers = {
                ws: {"running": w.running, "queue": w.queue_size, "current_job": w.current_job}
                for ws, w in ctx.workers.items()
            }
        return {
            "status": overall_status(results).value,
            "checks": [
                {"name": r.name, "status": r.status.value, "detail": r.detail} for r in results
            ],
            "workers": workers,
        }

    if frontend_dist is not None and (frontend_dist / "index.html").is_file():
        # Montado al final: /api y /health tienen prioridad; el resto sirve la SPA.
        app.mount("/", SpaStaticFiles(directory=frontend_dist, html=True), name="frontend")
    return app
