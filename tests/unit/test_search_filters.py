"""Filtros de search_knowledge: validación de texto a valores del dominio."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from wiki_agentica.application.chat.query import SearchFilters
from wiki_agentica.domain.states import Classification, SourceFormat


def test_empty_means_no_filter() -> None:
    assert SearchFilters.parse() == SearchFilters()
    assert SearchFilters().describe() == {}


def test_aliases_case_and_dates() -> None:
    f = SearchFilters.parse(
        ["PDF", "markdown", "jpg"], ["Confidential"], "2026-10-01", "2026-10-02T10:00:00-03:00"
    )
    assert f.formats == (SourceFormat.PDF, SourceFormat.MARKDOWN, SourceFormat.JPEG)
    assert f.classifications == (Classification.CONFIDENTIAL,)
    assert f.published_after == datetime(2026, 10, 1, tzinfo=UTC)  # sin zona: UTC
    assert f.published_before == datetime(2026, 10, 2, 10, tzinfo=timezone(timedelta(hours=-3)))
    assert f.describe()["formats"] == ["pdf", "md", "jpeg"]


@pytest.mark.parametrize(
    ("kwargs", "fragment"),
    [
        ({"formats": ["exe"]}, "formato desconocido"),
        ({"classifications": ["secreto"]}, "clasificación desconocida"),
        ({"published_after": "ayer"}, "fecha no válida"),
    ],
)
def test_invalid_values_are_explained(kwargs: dict[str, object], fragment: str) -> None:
    with pytest.raises(ValueError, match=fragment):
        SearchFilters.parse(**kwargs)  # type: ignore[arg-type]
