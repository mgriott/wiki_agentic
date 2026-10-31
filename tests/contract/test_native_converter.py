"""Conversión nativa de MD/TXT/CSV (ADR-026) y enrutamiento por formato."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.fakes.external import FakeConverter, make_conversion
from tests.fakes.system import FakeClock
from wiki_agentica.adapters.outbound.native.converter import (
    NativeTextConverter,
    RoutingConverter,
    markdown_from_csv,
    markdown_from_txt,
)
from wiki_agentica.application.ports import ConversionError, DocumentConverter
from wiki_agentica.application.ports.conversion import ConversionOptions
from wiki_agentica.domain.states import SourceFormat

OPTIONS = ConversionOptions()


def test_satisfies_port() -> None:
    assert isinstance(NativeTextConverter(FakeClock()), DocumentConverter)
    assert isinstance(RoutingConverter(FakeConverter(), {}), DocumentConverter)


async def test_markdown_is_kept_and_normalized(tmp_path: Path) -> None:
    path = tmp_path / "nota.md"
    path.write_bytes(b"\xef\xbb\xbf# T\xc3\xadtulo\r\n\r\nTexto")
    result = await NativeTextConverter(FakeClock()).convert(
        path, source_format=SourceFormat.MARKDOWN, options=OPTIONS
    )
    assert result.markdown == "# Título\n\nTexto\n"
    assert result.status == "success" and result.docling_json is None
    assert result.tool == "native" and result.endpoint == "native"
    assert result.converted_at >= result.submitted_at


async def test_latin1_text_does_not_fail(tmp_path: Path) -> None:
    path = tmp_path / "viejo.txt"
    path.write_bytes("Año de facturación".encode("latin-1"))
    result = await NativeTextConverter(FakeClock()).convert(
        path, source_format=SourceFormat.TXT, options=OPTIONS
    )
    assert result.markdown == "Año de facturación\n"


def test_txt_escapes_block_syntax() -> None:
    text = "# no es título\n- no es lista\n1. tampoco\n\nPárrafo normal  \n"
    assert markdown_from_txt(text) == (
        "\\# no es título\n\\- no es lista\n\\1. tampoco\n\nPárrafo normal\n"
    )


def test_csv_becomes_a_table() -> None:
    assert markdown_from_csv("país;total\nChile;1.200\nPerú|x;3\n") == (
        "| país | total |\n| --- | --- |\n| Chile | 1.200 |\n| Perú\\|x | 3 |\n"
    )
    assert markdown_from_csv("") == ""


async def test_unsupported_format_is_permanent_error(tmp_path: Path) -> None:
    path = tmp_path / "x.pdf"
    path.write_bytes(b"%PDF")
    with pytest.raises(ConversionError) as info:
        await NativeTextConverter(FakeClock()).convert(
            path, source_format=SourceFormat.PDF, options=OPTIONS
        )
    assert not info.value.transient


async def test_routing_sends_text_formats_to_native(tmp_path: Path) -> None:
    docling = FakeConverter()
    docling.default = lambda _p: make_conversion("# desde docling\n")
    router = RoutingConverter.with_native(
        docling, NativeTextConverter(FakeClock()), [SourceFormat.TXT, SourceFormat.PDF]
    )
    txt = tmp_path / "a.txt"
    txt.write_text("hola")
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF")
    assert (await router.convert(txt, source_format=SourceFormat.TXT, options=OPTIONS)).tool == (
        "native"
    )
    # PDF no es un formato de texto: se ignora en la ruta nativa y va a Docling
    out = await router.convert(pdf, source_format=SourceFormat.PDF, options=OPTIONS)
    assert out.markdown == "# desde docling\n"
    assert docling.calls == [pdf]
