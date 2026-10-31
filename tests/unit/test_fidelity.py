from __future__ import annotations

from wiki_agentica.domain.fidelity import (
    FidelityThresholds,
    assess_fidelity,
    extract_numbers,
    extract_terms,
)
from wiki_agentica.domain.models import ReferenceText, ReferenceUnit
from wiki_agentica.domain.states import FidelityOutcome, LocatorKind

PAGE1 = (
    "Informe de gestión anual. La facturación consolidada alcanzó 1.250 millones durante 2024, "
    "con un margen operativo del 18 por ciento y una plantilla de 3400 empleados en total."
)
PAGE2 = (
    "Perspectivas para el próximo ejercicio: expansión regional, inversión tecnológica "
    "de 75 millones y reducción de costes logísticos estimada en 12 por ciento."
)


def _ref(*pages: str) -> ReferenceText:
    units = tuple(
        ReferenceUnit(f"p{i}", LocatorKind.PAGES, text) for i, text in enumerate(pages, 1)
    )
    return ReferenceText("pdftotext", units)


def test_term_and_number_extraction() -> None:
    terms = extract_terms("Gestión GESTION año 2024 ab x1y 12ab ﬁnal")
    assert terms["gestion"] == 2
    assert "2024" not in terms  # puramente numérico
    assert "ab" not in terms  # < 3 caracteres
    assert "12ab" in terms
    assert "final" in terms  # ligadura plegada por NFKD
    assert set(extract_numbers("1.250,75 y 7 y 2024")) == {"250", "75", "2024"}


def test_hyphenated_line_breaks_in_reference_are_joined() -> None:
    assert "informacion" in extract_terms("la informa-\nción relevante")


def test_faithful_markdown_passes() -> None:
    md = f"# Informe\n\n{PAGE1}\n\n## Perspectivas\n\n{PAGE2}\n"
    report = assess_fidelity(md, _ref(PAGE1, PAGE2))
    assert report.outcome is FidelityOutcome.PASSED
    assert report.token_coverage == 1.0
    assert report.numeric_coverage == 1.0
    assert report.low_coverage_units == ()
    assert report.verifiable


def test_lossy_markdown_needs_review_and_points_to_page() -> None:
    md = f"# Informe\n\n{PAGE1}\n"  # falta la página 2
    report = assess_fidelity(md, _ref(PAGE1, PAGE2))
    assert report.outcome is FidelityOutcome.NEEDS_REVIEW
    assert report.low_coverage_units == ("p2",)
    assert "75" in report.missing_numbers_sample
    assert "expansion" in report.missing_terms_sample
    assert report.length_ratio is not None
    assert report.length_ratio < 0.7


def test_missing_numbers_alone_trigger_review() -> None:
    md = PAGE1.replace("1.250", "1.205") + "\n" + PAGE2
    report = assess_fidelity(md, _ref(PAGE1, PAGE2))
    assert report.token_coverage == 1.0
    assert report.outcome is FidelityOutcome.NEEDS_REVIEW
    assert report.missing_numbers_sample == ("250",)


def test_numbers_skipped_for_spreadsheets() -> None:
    md = PAGE1.replace("1.250", "1250")  # XLSX: cifras con otro formato
    report = assess_fidelity(md, _ref(PAGE1), check_numbers=False)
    assert report.numeric_coverage is None
    assert report.outcome is FidelityOutcome.PASSED


def test_no_reference_or_scanned_is_not_verifiable() -> None:
    assert assess_fidelity("# x", None).outcome is FidelityOutcome.NOT_VERIFIABLE
    scanned = _ref("  ", "ab", "")  # capa de texto casi vacía
    report = assess_fidelity("# Escaneado\n\ntexto OCR", scanned)
    assert report.outcome is FidelityOutcome.NOT_VERIFIABLE
    assert report.reference_tool == "pdftotext"
    assert not report.verifiable


def test_thresholds_are_configurable() -> None:
    md = f"{PAGE1}\n"
    lenient = FidelityThresholds(token=0.3, numeric=0.3)
    assert assess_fidelity(md, _ref(PAGE1, PAGE2), thresholds=lenient).outcome is (
        FidelityOutcome.PASSED
    )


def test_short_units_are_not_flagged() -> None:
    md = f"{PAGE1}\n{PAGE2}\n"
    report = assess_fidelity(md, _ref(PAGE1, PAGE2, "Página en blanco 3" + " " * 200))
    assert report.low_coverage_units == ()
