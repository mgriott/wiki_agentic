"""Docling Serve simulado (E2.4): misma forma de API que docling-serve 1.37.0.

Se usa en proceso vía ``httpx.ASGITransport`` y devuelve Markdown/JSON controlados por guion.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response


@dataclass
class ScriptedConversion:
    markdown: str
    json_content: dict[str, Any] | None = field(default_factory=lambda: {"texts": []})
    status: str = "success"
    errors: list[dict[str, Any]] = field(default_factory=list)
    polls_before_done: int = 1
    failure: dict[str, Any] | None = None  # → TaskFailureResult
    respond_zip: bool = False


@dataclass
class FakeDoclingState:
    scripts: dict[str, ScriptedConversion] = field(default_factory=dict)
    default: ScriptedConversion | None = None
    async_enabled: bool = True
    requests: list[dict[str, Any]] = field(default_factory=list)
    tasks: dict[str, tuple[ScriptedConversion, int]] = field(default_factory=dict)
    _ids: itertools.count[int] = field(default_factory=lambda: itertools.count(1))


def _payload(script: ScriptedConversion, filename: str) -> dict[str, Any]:
    return {
        "document": {
            "filename": filename,
            "md_content": script.markdown,
            "json_content": script.json_content,
        },
        "status": script.status,
        "errors": script.errors,
        "processing_time": 0.42,
        "timings": {},
    }


def create_fake_docling(state: FakeDoclingState) -> FastAPI:
    app = FastAPI()

    async def _read(request: Request) -> tuple[ScriptedConversion, str]:
        form = await request.form()
        upload = form["files"]
        filename = getattr(upload, "filename", "file")
        state.requests.append(
            {"filename": filename, "fields": {k: form.getlist(k) for k in form if k != "files"}}
        )
        script = state.scripts.get(filename) or state.default
        if script is None:
            raise KeyError(filename)
        return script, filename

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/version")
    def version() -> dict[str, str]:
        return {"docling-serve": "1.37.0-fake", "docling": "2.138.0"}

    @app.post("/v1/convert/file")
    async def convert_sync(request: Request) -> Response:
        script, filename = await _read(request)
        if script.respond_zip:
            return Response(b"PK\x03\x04", media_type="application/zip")
        return JSONResponse(_payload(script, filename))

    @app.post("/v1/convert/file/async")
    async def convert_async(request: Request) -> Response:
        if not state.async_enabled:
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        script, filename = await _read(request)
        task_id = f"task-{next(state._ids)}"
        state.tasks[task_id] = (script, 0)
        state.requests[-1]["task_id"] = task_id
        state.requests[-1]["filename"] = filename
        return JSONResponse({"task_id": task_id, "task_status": "pending"})

    @app.get("/v1/status/poll/{task_id}")
    def poll(task_id: str, wait: float = 0.0) -> dict[str, Any]:
        script, polls = state.tasks[task_id]
        polls += 1
        state.tasks[task_id] = (script, polls)
        if polls < script.polls_before_done:
            return {"task_id": task_id, "task_status": "started", "task_position": None}
        if script.failure is not None:
            return {"task_id": task_id, "task_status": "failure", "failure": script.failure}
        return {"task_id": task_id, "task_status": script.status}

    @app.get("/v1/result/{task_id}")
    def result(task_id: str) -> Response:
        script, _ = state.tasks[task_id]
        if script.respond_zip:
            return Response(b"PK\x03\x04", media_type="application/zip")
        filename = next(r["filename"] for r in state.requests if r.get("task_id") == task_id)
        return JSONResponse(_payload(script, filename))

    return app
