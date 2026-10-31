"""Conversión del original a Markdown + DoclingDocument JSON (§11.3 ``convert``)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from wiki_agentica.domain.pages import PAGE_BREAK_MARKER
from wiki_agentica.domain.states import SourceFormat

ConversionStatus = Literal["success", "partial_success", "skipped", "failure"]


@dataclass(frozen=True, slots=True)
class ConversionOptions:
    to_formats: tuple[str, ...] = ("md", "json")
    do_ocr: bool = True
    force_ocr: bool = False
    ocr_lang: tuple[str, ...] = ()
    table_mode: Literal["fast", "accurate"] = "accurate"
    image_export_mode: Literal["placeholder", "embedded", "referenced"] = "placeholder"
    # Docling Serve ≥ 1.37 (verificado en su OpenAPI); ver domain/pages.py y ADR-017
    page_break_placeholder: str | None = PAGE_BREAK_MARKER
    do_pdf_heading_hierarchy: bool = True
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ConversionResult:
    """Resultado de la conversión. Las horas se registran en el momento real (§5.4)."""

    status: ConversionStatus
    markdown: str
    docling_json: dict[str, Any] | None
    endpoint: str
    options: ConversionOptions
    submitted_at: datetime
    converted_at: datetime
    processing_time_s: float | None
    task_id: str | None = None
    errors: tuple[str, ...] = ()
    server_version: str | None = None
    tool: str = "docling-serve"  # "native" para la conversión sin Docling (ADR-026)


class ConversionError(Exception):
    """Fallo de conversión. ``transient`` indica si un reintento tiene sentido."""

    def __init__(self, message: str, *, transient: bool) -> None:
        super().__init__(message)
        self.transient = transient


@runtime_checkable
class DocumentConverter(Protocol):
    async def convert(
        self, path: Path, *, source_format: SourceFormat, options: ConversionOptions
    ) -> ConversionResult:
        """Convierte un archivo (uno por solicitud). Lanza :class:`ConversionError`."""
        ...
