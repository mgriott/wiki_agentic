"""Emisión de eventos de observabilidad con correlación (F2-E2, ADR-019).

Los identificadores de correlación (``request_id``, ``run_id``, ``thread_id``…) viven en
``contextvars``: se enlazan una vez (middleware HTTP, inicio de un grafo) y todos los eventos
emitidos dentro los heredan, también a través de ``await``.

Regla de privacidad: los campos van **sin contenido**. El texto (pregunta, prompt, fragmentos,
respuesta) va aparte, en ``content``, y el adaptador solo lo guarda con
``WIKI_TRACE_CONTENT=local``.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import time
import uuid
from collections.abc import Iterator, Mapping
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from wiki_agentica.application.ports.telemetry import NullTelemetry, Telemetry

CONTRACT_VERSION = 1
CORRELATION_KEYS = ("request_id", "trace_id", "run_id", "thread_id", "job_id", "workspace_id")

_context: ContextVar[Mapping[str, Any] | None] = ContextVar("telemetry_context", default=None)
_sink: Telemetry = NullTelemetry()  # global del proceso: lo fija bootstrap


def install(sink: Telemetry) -> None:
    """Fija el destino de los eventos (uno por proceso)."""
    global _sink
    _sink = sink


def current() -> Mapping[str, Any]:
    return _context.get() or {}


@contextlib.contextmanager
def bind(**fields: Any) -> Iterator[None]:
    """Agrega identificadores de correlación mientras dura el bloque."""
    token = _context.set({**current(), **{k: v for k, v in fields.items() if v is not None}})
    try:
        yield
    finally:
        _context.reset(token)


def ref(text: str) -> str:
    """Referencia estable y no reversible de un texto (consultas, argumentos)."""
    return "q:" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def emit(
    event: str,
    *,
    status: str = "ok",
    duration_ms: float | None = None,
    content: Mapping[str, Any] | None = None,
    **fields: Any,
) -> None:
    record: dict[str, Any] = {
        "event": event,
        "v": CONTRACT_VERSION,
        "ts": datetime.now(UTC).isoformat(),
        "status": status,
        **current(),
        **fields,
    }
    if "trace_id" not in record:
        record["trace_id"] = record.get("request_id") or record.get("run_id")
    if duration_ms is not None:
        record["duration_ms"] = round(duration_ms, 2)
    if content:
        record["content"] = dict(content)
    try:
        _sink.emit(record)
    except Exception:  # la observabilidad nunca rompe la funcionalidad
        return


class Span:
    """Intervalo medido: ``with span("tool.call", tool="x") as s: ...; s.set(evidence=3)``."""

    def __init__(self, event: str, fields: dict[str, Any]) -> None:
        self.event = event
        self.fields = fields
        self.content: dict[str, Any] = {}
        self.status = "ok"
        self.started = time.perf_counter()

    def set(self, **fields: Any) -> None:
        if "status" in fields:
            self.status = str(fields.pop("status"))
        self.fields.update(fields)

    def attach(self, **content: Any) -> None:
        self.content.update(content)

    def fail(self, exc: BaseException, status: str = "infra_error") -> None:
        self.status = status
        self.fields.setdefault("error_type", type(exc).__name__)
        self.fields.setdefault("error_code", error_code(exc))


@contextlib.contextmanager
def span(event: str, **fields: Any) -> Iterator[Span]:
    current_span = Span(event, dict(fields))
    try:
        yield current_span
    except (asyncio.CancelledError, GeneratorExit):
        current_span.status = "cancelled"  # p. ej. el navegador cerró la conexión SSE
        raise
    except BaseException as exc:
        if current_span.status == "ok":
            current_span.fail(exc)
        raise
    finally:
        emit(
            event,
            status=current_span.status,
            duration_ms=(time.perf_counter() - current_span.started) * 1000,
            content=current_span.content or None,
            **current_span.fields,
        )


def error_code(exc: BaseException) -> str:
    """Catálogo normalizado (contrato §5) a partir del tipo y el mensaje de la excepción."""
    name = type(exc).__name__.lower()
    text = f"{name} {exc}".lower()
    if "ratelimit" in name or "429" in text:
        return "LLM_RATE_LIMIT"
    if "timeout" in name or "timed out" in text:
        return "LLM_TIMEOUT"
    if "connection" in name or "connection error" in text:
        return "LLM_UNAVAILABLE"
    if "tool_use_failed" in text or "parsing failed" in text or "failed_generation" in text:
        return "LLM_BAD_OUTPUT"
    if "fts5" in text or "syntax error" in text:
        return "FTS_QUERY_SYNTAX"
    return "UNEXPECTED"


_stats: ContextVar[dict[str, Any] | None] = ContextVar("telemetry_run_stats", default=None)


@contextlib.contextmanager
def run_stats() -> Iterator[dict[str, Any]]:
    """Acumulador de una ejecución (chunks recuperados, entregados, citados…) compartido por los
    nodos del grafo: las tareas hijas heredan la referencia al mismo diccionario."""
    data = _empty_stats()
    token = _stats.set(data)
    try:
        yield data
    finally:
        _stats.reset(token)


def stats() -> dict[str, Any]:
    """Acumulador de la ejecución actual, o uno descartable fuera de una ejecución."""
    return _stats.get() or _empty_stats()


def _empty_stats() -> dict[str, Any]:
    return {"queries": [], "retrieved": set(), "delivered": set(), "truncated": set()}


def new_run_id() -> str:
    return f"RUN-{uuid.uuid4().hex[:20].upper()}"
