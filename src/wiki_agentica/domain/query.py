"""Saneamiento de consultas para FTS5 (§17). Puro.

La sintaxis FTS5 falla con comillas, paréntesis, ``-``, ``:``, ``*``… Se tokeniza, se quitan
*stopwords* (es/en), se cita cada término y se une con ``OR`` (por defecto) o ``AND``. Las frases
entre comillas del usuario se respetan como frase.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Literal

from wiki_agentica.domain.text import fold

_PHRASE_RE = re.compile(r'"([^"]+)"')
_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)

STOPWORDS: frozenset[str] = frozenset(
    fold(w)
    for w in (
        "a al algo algunas algunos ante antes como con contra cual cuales cuando de del desde "
        "donde dos el ella ellas ellos en entre era es esa ese eso esta este esto fue ha hay la "
        "las le les lo los mas me mi muy no nos o otra otro para pero por porque que quien se "
        "sea ser si sin sobre son su sus tambien te tiene todo tu un una uno unos y ya yo dice "
        "dicen segun "
        "the an and are as at be by for from has have how in is it its of on or that this to "
        "was were what when where which who why will with does do did about"
    ).split()
)


def _quote(text: str) -> str:
    return '"' + text.replace('"', '""') + '"'


TermExpander = Callable[[str], str | None]
MIN_STEM = 4  # raíces más cortas generan demasiadas coincidencias por prefijo


def truncation_stem(term: str) -> str | None:
    """Raíz aproximada sin diccionario: quita hasta 3 letras finales, conservando al menos 5."""
    if len(term) < 6:
        return None
    return term[: max(5, len(term) - 3)]


def _term(term: str, expand: TermExpander | None) -> str:
    stem = expand(term) if expand else None
    if not stem or stem == term or len(stem) < MIN_STEM:
        return _quote(term)
    # el término exacto sigue sumando a BM25: coincide con ambos y queda por encima del prefijo
    return f"({_quote(term)} OR {_quote(stem)}*)"


def query_terms(raw: str, expand: TermExpander | None = None) -> list[str]:
    """Raíces de búsqueda (sin tildes ni mayúsculas) de los términos útiles de la consulta.

    Mismos criterios que ``sanitize_fts_query``: sin *stopwords*, sin repetidos y, con ``expand``,
    cada término se reduce a su raíz (si es lo bastante larga). Sirve para decidir qué parte de un
    texto largo responde a la pregunta."""
    tokens = [t.lower() for t in _TOKEN_RE.findall(_PHRASE_RE.sub(r" \1 ", raw))]
    useful = [t for t in tokens if fold(t) not in STOPWORDS]
    terms: list[str] = []
    for term in dict.fromkeys(useful or tokens):
        stem = expand(term) if expand else None
        terms.append(fold(stem if stem and len(stem) >= MIN_STEM else term))
    return list(dict.fromkeys(terms))


def sanitize_fts_query(
    raw: str, mode: Literal["or", "and"] = "or", expand: TermExpander | None = None
) -> str | None:
    """Expresión ``MATCH`` segura, o ``None`` si la consulta no tiene términos útiles.

    Con ``expand``, cada término suelto se amplía con su raíz como prefijo (``"x" OR "raiz"*``);
    las frases entre comillas se respetan tal cual."""
    phrases = [p.strip() for p in _PHRASE_RE.findall(raw) if _TOKEN_RE.search(p)]
    rest = _PHRASE_RE.sub(" ", raw)
    tokens = [t.lower() for t in _TOKEN_RE.findall(rest)]
    useful = [t for t in tokens if fold(t) not in STOPWORDS]
    terms = list(dict.fromkeys(useful or tokens))
    parts = [_quote(" ".join(_TOKEN_RE.findall(p.lower()))) for p in phrases]
    parts += [_term(t, expand) for t in terms]
    if not parts:
        return None
    return f" {mode.upper()} ".join(parts)
