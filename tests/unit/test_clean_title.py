"""Títulos repetidos que deja la conversión de un PDF (ADR-032)."""

from __future__ import annotations

import pytest

from wiki_agentica.domain.markdown import clean_title

LONG = "EL FUTURO HOGAR DEL NOVIO CELESTIAL Y LA NOVIA TERRENAL"
MIXED = "El Futuro Hogar Del Novio Celestial Y La Novia Terrenal"


def test_repeated_title_keeps_one_copy_preferring_mixed_case() -> None:
    assert clean_title(f"{LONG} {MIXED} {LONG}") == MIXED


@pytest.mark.parametrize("title", ["Informe anual", "Rapture", "Ley de la Ley", "Sin título"])
def test_normal_titles_do_not_change(title: str) -> None:
    assert clean_title(title) == title


def test_repetition_ignores_punctuation_and_case() -> None:
    assert clean_title("Plan 2024 plan 2024") == "Plan 2024"
