"""Procedencia contra salidas REALES de docling-serve 1.37.0 (tests/fixtures/docling/*.json)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from wiki_agentica.domain.markdown import normalize_markdown
from wiki_agentica.domain.models import Locator
from wiki_agentica.domain.pages import split_page_markers
from wiki_agentica.domain.provenance import build_provenance, plain
from wiki_agentica.domain.states import LocatorKind, SourceFormat

FIXTURES = Path(__file__).parents[1] / "fixtures" / "docling"


def _load(name: str) -> tuple[str, dict[str, Any]]:
    data = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return data["md"], data["json"]


def _locate(fmt: SourceFormat, name: str, needle: str) -> Locator:
    md, js = _load(name)
    clean, page_map = split_page_markers(normalize_markdown(md).text)
    index = build_provenance(js, fmt, page_map)
    start = clean.index(needle)
    end = start + len(needle)
    return index.locate(clean[start:end], start, end)


def test_plain_strips_markdown_syntax() -> None:
    assert plain("## Título | **Región** |\n|---|---|\n- Ítem") == "titulo region item"


def test_pdf_pages_from_markers() -> None:
    assert _locate(SourceFormat.PDF, "pdf", "Perspectivas para el").pages == (2,)
    loc = _locate(SourceFormat.PDF, "pdf", "Informe de gestión")
    assert (loc.kind, loc.pages) == (LocatorKind.PAGES, (1,))


def test_pdf_falls_back_to_prefix_matching_without_markers() -> None:
    _, js = _load("pdf")
    index = build_provenance(js, SourceFormat.PDF, page_map=None)
    chunk = "Perspectivas para el próximo ejercicio: expansión regional"
    assert index.locate(chunk, 0, len(chunk)).pages == (2,)


@pytest.mark.parametrize(
    ("needle", "sheet"),
    [("| Región   |   Importe |   Variación |", "Ventas"), ("| Concepto   |   Monto |", "Costes")],
)
def test_xlsx_sheets_from_groups(needle: str, sheet: str) -> None:
    loc = _locate(SourceFormat.XLSX, "xlsx", needle)
    assert (loc.kind, loc.sheets) == (LocatorKind.SHEETS, (sheet,))


def test_xlsx_ignores_shifted_page_markers() -> None:
    md, js = _load("xlsx")
    _, page_map = split_page_markers(md)
    index = build_provenance(js, SourceFormat.XLSX, page_map)
    assert not index.uses_page_map


@pytest.mark.parametrize(
    ("needle", "slide"),
    [
        ("Facturación consolidada récord", 1),
        ("Expansión regional prevista", 2),
        ("Gracias por su atención", 3),
    ],
)
def test_pptx_slides_from_prov(needle: str, slide: int) -> None:
    loc = _locate(SourceFormat.PPTX, "pptx", needle)
    assert (loc.kind, loc.slides) == (LocatorKind.SLIDES, (slide,))


def test_pptx_speaker_notes_are_not_anchors() -> None:
    _, js = _load("pptx")
    index = build_provenance(js, SourceFormat.PPTX)
    assert all("orador" not in a.needle for a in index.anchors)


def test_docx_has_section_locator() -> None:
    loc = _locate(SourceFormat.DOCX, "docx", "Informe de gestión")
    assert loc.kind is LocatorKind.SECTION


def test_image_single_page() -> None:
    md, js = _load("png")
    index = build_provenance(js, SourceFormat.PNG, None)
    text = normalize_markdown(md).text
    assert index.locate(text, 0, len(text)).pages == (1,)


def test_without_json_everything_is_section() -> None:
    index = build_provenance(None, SourceFormat.PDF)
    assert index.locate("x", 0, 1).kind is LocatorKind.SECTION
