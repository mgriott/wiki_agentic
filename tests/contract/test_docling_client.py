"""Cliente Docling contra el servidor simulado (async, fallback sync, fallos, zip, red)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from tests.fakes.docling_server import FakeDoclingState, ScriptedConversion, create_fake_docling
from tests.fakes.system import FakeClock
from wiki_agentica.adapters.outbound.docling_serve.client import (
    ASYNC_ENDPOINT,
    SYNC_ENDPOINT,
    DoclingServeConverter,
    options_to_form,
)
from wiki_agentica.application.ports import ConversionError, ConversionOptions, DocumentConverter
from wiki_agentica.domain.pages import PAGE_BREAK_MARKER
from wiki_agentica.domain.states import SourceFormat

MD = f"# Informe\n\nuno\n\n{PAGE_BREAK_MARKER}\n\ndos\n"


@pytest.fixture
def pdf(tmp_path: Path) -> Path:
    path = tmp_path / "Rapture.pdf"
    path.write_bytes(b"%PDF-1.7 fake")
    return path


def _converter(state: FakeDoclingState, clock: FakeClock | None = None) -> DoclingServeConverter:
    transport = httpx.ASGITransport(app=create_fake_docling(state))
    return DoclingServeConverter(
        "http://docling.test",
        clock or FakeClock(),
        api_key="k",
        timeout_s=5,
        poll_interval_s=0.01,
        transport=transport,
    )


def test_form_fields() -> None:
    form = options_to_form(ConversionOptions(ocr_lang=("es", "en"), extra={"page_range": [1, 3]}))
    assert form.count(("to_formats", "md")) == 1
    assert ("to_formats", "json") in form
    assert ("md_page_break_placeholder", PAGE_BREAK_MARKER) in form
    assert ("do_pdf_heading_hierarchy", "true") in form
    assert ("ocr_lang", "en") in form
    assert ("page_range", "3") in form


async def test_async_flow_records_real_times_and_options(pdf: Path) -> None:
    state = FakeDoclingState(default=ScriptedConversion(MD, polls_before_done=3))
    clock = FakeClock()
    converter: DocumentConverter = _converter(state, clock)
    result = await converter.convert(
        pdf, source_format=SourceFormat.PDF, options=ConversionOptions()
    )
    assert result.status == "success"
    assert result.markdown == MD
    assert result.endpoint == ASYNC_ENDPOINT
    assert result.task_id == "task-1"
    assert result.server_version == "1.37.0-fake"
    assert result.processing_time_s == 0.42
    assert result.converted_at > result.submitted_at
    sent = state.requests[0]
    assert sent["filename"] == "Rapture.pdf"
    assert sent["fields"]["to_formats"] == ["md", "json"]
    assert sent["fields"]["md_page_break_placeholder"] == [PAGE_BREAK_MARKER]
    assert state.tasks["task-1"][1] == 3  # sondeó hasta terminar


async def test_falls_back_to_sync_when_async_missing(pdf: Path) -> None:
    state = FakeDoclingState(default=ScriptedConversion(MD), async_enabled=False)
    result = await _converter(state).convert(
        pdf, source_format=SourceFormat.PDF, options=ConversionOptions()
    )
    assert result.endpoint == SYNC_ENDPOINT
    assert result.task_id is None


async def test_partial_success_is_returned_with_errors(pdf: Path) -> None:
    script = ScriptedConversion(MD, status="partial_success", errors=[{"error_message": "p3"}])
    result = await _converter(FakeDoclingState(default=script)).convert(
        pdf, source_format=SourceFormat.PDF, options=ConversionOptions()
    )
    assert result.status == "partial_success"
    assert result.errors == ("p3",)


@pytest.mark.parametrize(
    ("script", "transient", "fragment"),
    [
        (ScriptedConversion(MD, status="failure", errors=[{"error_message": "x"}]), False, "x"),
        (ScriptedConversion(MD, status="skipped"), False, "skipped"),
        (
            ScriptedConversion(
                MD, failure={"category": "timeout", "message": "lento", "retryable": True}
            ),
            True,
            "lento",
        ),
        (ScriptedConversion(MD, respond_zip=True), False, "zip"),
    ],
)
async def test_failures_are_classified(
    pdf: Path, script: ScriptedConversion, transient: bool, fragment: str
) -> None:
    with pytest.raises(ConversionError) as info:
        await _converter(FakeDoclingState(default=script)).convert(
            pdf, source_format=SourceFormat.PDF, options=ConversionOptions()
        )
    assert info.value.transient is transient
    assert fragment in str(info.value)


async def test_poll_timeout_is_not_retried_and_says_which_setting_to_raise(pdf: Path) -> None:
    """Una conversión lenta no se reenvía (la tarea anterior sigue en el servidor): se informa."""
    state = FakeDoclingState(default=ScriptedConversion(MD, polls_before_done=10**6))
    converter = _converter(state)
    converter.timeout_s = 0.05
    with pytest.raises(ConversionError) as info:
        await converter.convert(pdf, source_format=SourceFormat.PDF, options=ConversionOptions())
    assert not info.value.transient
    assert "WIKI_DOCLING_TIMEOUT_S" in str(info.value)


@respx.mock
async def test_network_and_http_errors(pdf: Path) -> None:
    base = "http://docling.net"
    respx.get(f"{base}/version").respond(json={"docling-serve": "1.37.0"})
    route = respx.post(f"{base}{ASYNC_ENDPOINT}")
    converter = DoclingServeConverter(base, FakeClock(), poll_interval_s=0.01)

    route.mock(side_effect=httpx.ConnectError("refused"))
    with pytest.raises(ConversionError) as info:
        await converter.convert(pdf, source_format=SourceFormat.PDF, options=ConversionOptions())
    assert info.value.transient

    route.mock(return_value=httpx.Response(503, text="ocupado"))
    with pytest.raises(ConversionError) as info:
        await converter.convert(pdf, source_format=SourceFormat.PDF, options=ConversionOptions())
    assert info.value.transient

    route.mock(return_value=httpx.Response(422, json={"detail": "bad"}))
    with pytest.raises(ConversionError) as info:
        await converter.convert(pdf, source_format=SourceFormat.PDF, options=ConversionOptions())
    assert not info.value.transient
    assert route.calls[-1].request.headers.get("X-Api-Key") is None
