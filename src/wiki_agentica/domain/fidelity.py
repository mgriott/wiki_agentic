"""Fidelidad automatizada ``reference-coverage-v1`` (§13.2). Puro, sin I/O.

Compara el Markdown con el texto de un extractor independiente. Detecta **omisiones**; no detecta
errores de orden de lectura, celdas desplazadas ni cifras mal asociadas (para eso: revisión humana).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from wiki_agentica.domain.models import FidelityReport, ReferenceText
from wiki_agentica.domain.states import FidelityOutcome
from wiki_agentica.domain.text import IMAGE_PLACEHOLDER, fold, join_hyphenated_breaks

METHOD = "reference-coverage-v1"

_TERM_RE = re.compile(r"[^\W_]{3,}")  # alfanuméricos de ≥ 3 caracteres
_NUMBER_RE = re.compile(r"\d{2,}")  # secuencias de ≥ 2 dígitos


@dataclass(frozen=True, slots=True)
class FidelityThresholds:
    token: float = 0.90
    numeric: float = 0.95
    min_chars_per_unit: int = 100  # por debajo: capa de texto escasa ⇒ no verificable
    min_unit_terms: int = 5  # unidades con menos términos no se señalan (ruido)
    sample_size: int = 20


def _prepare(text: str) -> str:
    return fold(join_hyphenated_breaks(text))


def extract_terms(text: str) -> Counter[str]:
    """Términos de ≥ 3 caracteres alfanuméricos que no son puramente numéricos."""
    return Counter(t for t in _TERM_RE.findall(_prepare(text)) if not t.isdigit())


def extract_numbers(text: str) -> Counter[str]:
    return Counter(_NUMBER_RE.findall(_prepare(text)))


def _coverage(reference: Counter[str], target: set[str]) -> float | None:
    if not reference:
        return None
    return sum(1 for term in reference if term in target) / len(reference)


def _missing_sample(reference: Counter[str], target: set[str], size: int) -> tuple[str, ...]:
    missing = [(term, n) for term, n in reference.items() if term not in target]
    missing.sort(key=lambda item: (-item[1], item[0]))
    return tuple(term for term, _ in missing[:size])


def _below(value: float | None, threshold: float) -> bool:
    return value is not None and value < threshold


def assess_fidelity(
    markdown: str,
    reference: ReferenceText | None,
    *,
    thresholds: FidelityThresholds | None = None,
    check_numbers: bool = True,
) -> FidelityReport:
    """Calcula coberturas global y por unidad. ``check_numbers=False`` para XLSX (§13.2.3)."""
    th = thresholds or FidelityThresholds()
    if reference is None or not reference.units:
        return FidelityReport(METHOD, FidelityOutcome.NOT_VERIFIABLE, None)

    ref_chars = sum(len(u.text.strip()) for u in reference.units)
    if ref_chars / len(reference.units) < th.min_chars_per_unit:
        return FidelityReport(METHOD, FidelityOutcome.NOT_VERIFIABLE, reference.tool)

    md_text = markdown.replace(IMAGE_PLACEHOLDER, " ")
    md_terms = set(extract_terms(md_text))
    md_numbers = set(extract_numbers(md_text))

    ref_terms = extract_terms(reference.full_text)
    ref_numbers = extract_numbers(reference.full_text) if check_numbers else Counter[str]()
    if not ref_terms:
        return FidelityReport(METHOD, FidelityOutcome.NOT_VERIFIABLE, reference.tool)

    token_cov = _coverage(ref_terms, md_terms)
    numeric_cov = _coverage(ref_numbers, md_numbers) if check_numbers else None

    low_units: list[str] = []
    for unit in reference.units:
        unit_terms = extract_terms(unit.text)
        if len(unit_terms) < th.min_unit_terms:
            continue
        unit_numbers = extract_numbers(unit.text) if check_numbers else Counter[str]()
        if _below(_coverage(unit_terms, md_terms), th.token) or _below(
            _coverage(unit_numbers, md_numbers), th.numeric
        ):
            low_units.append(unit.label)

    passed = not _below(token_cov, th.token) and not _below(numeric_cov, th.numeric)
    ref_len = len(_prepare(reference.full_text))
    return FidelityReport(
        method=METHOD,
        outcome=FidelityOutcome.PASSED if passed else FidelityOutcome.NEEDS_REVIEW,
        reference_tool=reference.tool,
        token_coverage=round(token_cov, 4) if token_cov is not None else None,
        numeric_coverage=round(numeric_cov, 4) if numeric_cov is not None else None,
        low_coverage_units=tuple(low_units),
        missing_terms_sample=_missing_sample(ref_terms, md_terms, th.sample_size),
        missing_numbers_sample=_missing_sample(ref_numbers, md_numbers, th.sample_size),
        length_ratio=round(len(_prepare(md_text)) / ref_len, 4) if ref_len else None,
    )
