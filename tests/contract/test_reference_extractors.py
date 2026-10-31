from __future__ import annotations

from pathlib import Path

import pytest

from tests.fixtures import generators as gen
from wiki_agentica.adapters.outbound.extractors.reference import (
    CompositeReferenceExtractor,
    PdfTextExtractor,
)
from wiki_agentica.application.ports import ReferenceExtractor
from wiki_agentica.domain.fidelity import assess_fidelity
from wiki_agentica.domain.states import FidelityOutcome, LocatorKind, SourceFormat

extractor: ReferenceExtractor = CompositeReferenceExtractor()
needs_poppler = pytest.mark.skipif(
    not PdfTextExtractor().available(), reason="poppler-utils no instalado"
)


@needs_poppler
def test_pdf_pages_are_split(tmp_path: Path) -> None:
    ref = extractor.extract(gen.make_pdf(tmp_path / "a.pdf"), SourceFormat.PDF)
    assert ref is not None
    assert ref.tool == "pdftotext"
    assert [u.label for u in ref.units] == ["p1", "p2"]
    assert "1250" in ref.units[0].text
    assert "logísticos" in ref.units[1].text


@needs_poppler
def test_pdf_reference_detects_a_lossy_conversion(tmp_path: Path) -> None:
    ref = extractor.extract(gen.make_pdf(tmp_path / "a.pdf"), SourceFormat.PDF)
    lossy = f"# Sección 1\n\n{gen.INFORME_P1}\n"
    report = assess_fidelity(lossy, ref)
    assert report.outcome is FidelityOutcome.NEEDS_REVIEW
    assert report.low_coverage_units == ("p2",)


def test_docx_excludes_headers(tmp_path: Path) -> None:
    ref = extractor.extract(gen.make_docx(tmp_path / "a.docx"), SourceFormat.DOCX)
    assert ref is not None
    text = ref.full_text
    assert "Informe anual" in text
    assert "Norte" in text  # celdas de tabla
    assert "confidencial" not in text
    assert ref.units[0].kind is LocatorKind.SECTION


def test_xlsx_units_per_sheet(tmp_path: Path) -> None:
    ref = extractor.extract(gen.make_xlsx(tmp_path / "a.xlsx"), SourceFormat.XLSX)
    assert ref is not None
    assert [(u.label, u.kind) for u in ref.units] == [
        ("Ventas", LocatorKind.SHEETS),
        ("Costes", LocatorKind.SHEETS),
    ]
    assert "Región" in ref.units[0].text
    assert "Logística" in ref.units[1].text


def test_pptx_slides_in_order_without_notes(tmp_path: Path) -> None:
    ref = extractor.extract(gen.make_pptx(tmp_path / "a.pptx"), SourceFormat.PPTX)
    assert ref is not None
    assert [u.label for u in ref.units] == ["slide1", "slide2", "slide3"]
    assert "Resultados 2024" in ref.units[0].text
    assert "Nota del orador" not in ref.full_text


def test_html_strips_scripts_and_styles(tmp_path: Path) -> None:
    ref = extractor.extract(gen.make_html(tmp_path / "a.html"), SourceFormat.HTML)
    assert ref is not None
    assert "Informe" in ref.full_text
    assert "oculto" not in ref.full_text
    assert "color" not in ref.full_text


def test_images_are_not_verifiable(tmp_path: Path) -> None:
    assert not extractor.supports(SourceFormat.PNG)
    assert extractor.extract(gen.make_png(tmp_path / "a.png"), SourceFormat.PNG) is None


def test_plain_text_latin1_fallback(tmp_path: Path) -> None:
    path = tmp_path / "a.csv"
    path.write_bytes("año;importe\n2024;1250\n".encode("latin-1"))
    ref = extractor.extract(path, SourceFormat.CSV)
    assert ref is not None
    assert "año" in ref.full_text
