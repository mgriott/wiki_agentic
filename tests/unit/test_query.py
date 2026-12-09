from __future__ import annotations

import pytest

from wiki_agentica.domain.query import query_terms, sanitize_fts_query, truncation_stem


@pytest.mark.parametrize(
    ("raw", "mode", "expected"),
    [
        ("¿Cuáles fueron las ventas de 2024?", "or", '"fueron" OR "ventas" OR "2024"'),
        ("ventas costes", "and", '"ventas" AND "costes"'),
        ('el "margen operativo" anual', "or", '"margen operativo" OR "anual"'),
        # operadores FTS5 neutralizados; "a", "or", "and", "y" son stopwords
        ('a OR b) AND "x" NOT -y: z*', "or", '"x" OR "b" OR "not" OR "z"'),
        ("de la que", "or", '"de" OR "la" OR "que"'),  # solo stopwords: se conservan
        ("Ventas ventas VENTAS", "or", '"ventas"'),
    ],
)
def test_sanitize(raw: str, mode: str, expected: str) -> None:
    assert sanitize_fts_query(raw, mode) == expected  # type: ignore[arg-type]


@pytest.mark.parametrize("raw", ["", "   ", "¿?¡!", '""', "-:*()"])
def test_empty_queries(raw: str) -> None:
    assert sanitize_fts_query(raw) is None


def test_truncation_stem() -> None:
    from wiki_agentica.domain.query import truncation_stem

    assert truncation_stem("vigilias") == "vigil"
    assert truncation_stem("predicaron") == "predica"
    assert truncation_stem("casas") is None  # corto: se busca exacto


def test_expansion_adds_prefix_alternative_but_not_to_phrases() -> None:
    def stem(term: str) -> str | None:
        return {"anuncie": "anunci", "sello": "sell", "dios": "dio"}.get(term)

    assert (
        sanitize_fts_query('anuncie "quinto sello" sello dios', "and", stem)
        == '"quinto sello" AND ("anuncie" OR "anunci"*) AND ("sello" OR "sell"*) AND "dios"'
    )


def test_query_terms_drop_stopwords_accents_and_repeats() -> None:
    assert query_terms("¿Qué es la Trompeta? La trompeta") == ["trompeta"]


def test_query_terms_use_the_expander_stem_when_long_enough() -> None:
    assert query_terms("vigilias nocturnas", truncation_stem) == ["vigil", "noctur"]
    assert query_terms("sol", truncation_stem) == ["sol"]
    assert query_terms('el "águila real"') == ["aguila", "real"]
