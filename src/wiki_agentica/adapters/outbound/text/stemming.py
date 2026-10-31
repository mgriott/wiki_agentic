"""Expansores de consulta por raíz para BM25 (F2-E7): solo cambian la consulta, no el índice."""

from __future__ import annotations

import importlib
from typing import Any, Literal

from wiki_agentica.domain.query import TermExpander, truncation_stem

QueryExpansion = Literal["none", "truncate", "snowball"]


class StemmerUnavailableError(Exception):
    pass


def build_expander(kind: QueryExpansion, language: str = "spanish") -> TermExpander | None:
    if kind == "none":
        return None
    if kind == "truncate":
        return truncation_stem
    try:
        module: Any = importlib.import_module("snowballstemmer")
    except ImportError as exc:
        raise StemmerUnavailableError(
            "WIKI_QUERY_EXPANSION=snowball requiere el paquete snowballstemmer"
        ) from exc
    stemmer = module.stemmer(language)

    def snowball(term: str) -> str | None:
        stem: str = stemmer.stemWord(term)
        return stem

    return snowball
