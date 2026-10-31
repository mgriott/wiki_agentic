"""Emisión y correlación de telemetría (F2-E2)."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator, Mapping
from typing import Any

import pytest

from wiki_agentica.application import telemetry
from wiki_agentica.application.ports.telemetry import NullTelemetry


class ListSink:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def emit(self, event: Mapping[str, Any]) -> None:
        self.events.append(dict(event))


@pytest.fixture
def sink() -> Iterator[ListSink]:
    captured = ListSink()
    telemetry.install(captured)
    yield captured
    telemetry.install(NullTelemetry())


def test_bound_ids_reach_events_including_child_tasks(sink: ListSink) -> None:
    async def child() -> None:
        telemetry.emit("tool.call", tool="x")

    async def main() -> None:
        with telemetry.bind(run_id="RUN-1", thread_id="THR-1"):
            await asyncio.create_task(child())
        telemetry.emit("outside")

    asyncio.run(main())
    inside, outside = sink.events
    assert inside["run_id"] == "RUN-1" and inside["thread_id"] == "THR-1"
    assert inside["trace_id"] == "RUN-1" and inside["v"] == 1 and inside["status"] == "ok"
    assert "run_id" not in outside


def test_span_measures_and_classifies_failures(sink: ListSink) -> None:
    with telemetry.span("retrieval.search", component="x") as span:
        span.set(returned=3, status="functional_error")
        span.attach(query="texto")
    with pytest.raises(ConnectionError), telemetry.span("llm.call"):
        raise ConnectionError("Connection error.")
    ok, failed = sink.events
    assert ok["returned"] == 3 and ok["status"] == "functional_error" and ok["duration_ms"] >= 0
    assert ok["content"] == {"query": "texto"}
    assert failed["status"] == "infra_error" and failed["error_code"] == "LLM_UNAVAILABLE"


def test_a_failing_sink_never_breaks_the_caller() -> None:
    class Broken:
        def emit(self, event: Mapping[str, Any]) -> None:
            raise RuntimeError("disco lleno")

    telemetry.install(Broken())
    try:
        telemetry.emit("x")  # no lanza
    finally:
        telemetry.install(NullTelemetry())


@pytest.mark.parametrize(
    ("exc", "code"),
    [
        (RuntimeError("Error code: 429 - rate limit"), "LLM_RATE_LIMIT"),
        (TimeoutError("timed out"), "LLM_TIMEOUT"),
        (RuntimeError("tool_use_failed: Parsing failed"), "LLM_BAD_OUTPUT"),
        (ValueError("otra cosa"), "UNEXPECTED"),
    ],
)
def test_error_codes(exc: Exception, code: str) -> None:
    assert telemetry.error_code(exc) == code


def test_ref_is_stable_and_does_not_leak_the_text() -> None:
    assert telemetry.ref("facturación 2024") == telemetry.ref("facturación 2024")
    assert "facturación" not in telemetry.ref("facturación 2024")


def test_cancellation_is_not_an_error(sink: ListSink) -> None:
    with pytest.raises(asyncio.CancelledError), telemetry.span("graph.run"):
        raise asyncio.CancelledError
    assert sink.events[0]["status"] == "cancelled" and "error_code" not in sink.events[0]
