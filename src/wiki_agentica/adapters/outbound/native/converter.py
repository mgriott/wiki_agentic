"""Conversión nativa de formatos de texto (ADR-026): Markdown, TXT y CSV sin Docling.

Estos formatos ya son texto: enviarlos a Docling cuesta una petición HTTP y segundos por archivo
sin ganar estructura. ``RoutingConverter`` elige el conversor por formato; el resto sigue en
Docling. La fidelidad se sigue midiendo contra el extractor de referencia de texto plano.
"""

from __future__ import annotations

import asyncio
import csv
import io
import re
from collections.abc import Collection, Mapping
from pathlib import Path

from wiki_agentica.application.ports.conversion import (
    ConversionError,
    ConversionOptions,
    ConversionResult,
    DocumentConverter,
)
from wiki_agentica.application.ports.system import Clock
from wiki_agentica.domain.states import SourceFormat

ENDPOINT = "native"
NATIVE_CAPABLE: frozenset[SourceFormat] = frozenset(
    {SourceFormat.MARKDOWN, SourceFormat.TXT, SourceFormat.CSV}
)

# Al inicio de una línea de texto plano, estos prefijos cambiarían el significado en Markdown.
_BLOCK_PREFIX = re.compile(r"^(\s{0,3})(#{1,6}\s|>|[-+*]\s|\d{1,9}[.)]\s|```|~~~|\||={3,}|-{3,})")


def decode_text(raw: bytes) -> str:
    """UTF-8 (con o sin BOM); si no lo es, latin-1, que nunca falla."""
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def markdown_from_txt(text: str) -> str:
    """Párrafos separados por líneas en blanco; se escapan los prefijos de bloque."""
    lines = [
        _BLOCK_PREFIX.sub(lambda m: m.group(1) + "\\" + m.group(2), line)
        for line in text.split("\n")
    ]
    out = "\n".join(line.rstrip() for line in lines).strip("\n")
    return out + "\n" if out else ""


def markdown_from_csv(text: str) -> str:
    """Tabla Markdown: la primera fila es el encabezado. ``|`` se escapa en las celdas."""
    sample = text[:4096]
    try:
        dialect: type[csv.Dialect] | csv.Dialect = csv.Sniffer().sniff(sample, ",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [row for row in csv.reader(io.StringIO(text), dialect) if any(c.strip() for c in row)]
    if not rows:
        return ""
    width = max(len(row) for row in rows)

    def line(cells: list[str]) -> str:
        padded = [c.strip().replace("|", "\\|").replace("\n", " ") for c in cells]
        padded += [""] * (width - len(cells))
        return "| " + " | ".join(padded) + " |"

    header, *body = rows
    return (
        "\n".join([line(header), "| " + " | ".join(["---"] * width) + " |", *map(line, body)])
        + "\n"
    )


class NativeTextConverter:
    """Implementa ``DocumentConverter`` para los formatos de ``NATIVE_CAPABLE``."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock

    async def convert(
        self, path: Path, *, source_format: SourceFormat, options: ConversionOptions
    ) -> ConversionResult:
        submitted_at = self.clock.now()
        try:
            raw = await asyncio.to_thread(path.read_bytes)
        except OSError as exc:
            raise ConversionError(f"no se pudo leer {path.name}: {exc}", transient=False) from exc
        text = decode_text(raw)
        match source_format:
            case SourceFormat.MARKDOWN:
                markdown = text if text.endswith("\n") or not text else text + "\n"
            case SourceFormat.TXT:
                markdown = markdown_from_txt(text)
            case SourceFormat.CSV:
                markdown = markdown_from_csv(text)
            case _:
                raise ConversionError(
                    f"conversión nativa no disponible para {source_format.value}", transient=False
                )
        converted_at = self.clock.now()
        return ConversionResult(
            status="success",
            markdown=markdown,
            docling_json=None,
            endpoint=ENDPOINT,
            options=options,
            submitted_at=submitted_at,
            converted_at=converted_at,
            processing_time_s=(converted_at - submitted_at).total_seconds(),
            tool=ENDPOINT,
        )


class RoutingConverter:
    """Implementa ``DocumentConverter``: un conversor por formato y uno por defecto (Docling)."""

    def __init__(
        self, default: DocumentConverter, routes: Mapping[SourceFormat, DocumentConverter]
    ) -> None:
        self.default = default
        self.routes = dict(routes)

    @classmethod
    def with_native(
        cls,
        default: DocumentConverter,
        native: DocumentConverter,
        formats: Collection[SourceFormat],
    ) -> RoutingConverter:
        return cls(default, {fmt: native for fmt in formats if fmt in NATIVE_CAPABLE})

    async def convert(
        self, path: Path, *, source_format: SourceFormat, options: ConversionOptions
    ) -> ConversionResult:
        converter = self.routes.get(source_format, self.default)
        return await converter.convert(path, source_format=source_format, options=options)
