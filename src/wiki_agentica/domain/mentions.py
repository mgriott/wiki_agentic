"""Qué documentos nombra una pregunta (F2-E6, ADR-032). Puro: sin E/S.

Una pregunta como «¿qué dicen El Rapto y El Quinto Sello sobre…?» nombra dos documentos. El ranking
global puede llenarse con uno solo; reconocer los nombres permite garantizar evidencia de cada uno.

Un documento tiene varios nombres posibles: el título registrado, el nombre del archivo original y
la primera línea del texto (el título tal como se imprimió: «EL RAPTO» aunque el título registrado
sea «Rapture»). Se acepta una mención parcial de un nombre largo («El Futuro Hogar Del Novio
Celestial» por «El Futuro Hogar Del Novio Celestial Y La Novia Terrenal»).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from wiki_agentica.domain.markdown import clean_title

MIN_ALIAS_CHARS = 6  # «el rapto» sí; un nombre de una sola palabra corta, no
MAX_ALIAS_CHARS = 80  # títulos repetidos o con metadatos no sirven como nombre
MIN_RUN_WORDS = 3  # un nombre largo se reconoce con 3 palabras seguidas (menos si es más corto)
MIN_PREFIX_CHARS = 10  # o con 2 palabras si abren el nombre («futuro hogar» por «El Futuro Hogar…»)
MIN_TOKENS_FOR_PREFIX = (
    4  # ...pero solo en títulos largos: en uno corto, 2 palabras ya son casi todo
)
MAX_HEADING_WORDS = 12  # una primera línea más larga es texto, no un título
_SENTENCE_END = (".", ":", ";", ",", "?", "!", "…")
_ARTICLES = frozenset({"el", "la", "los", "las", "un", "una"})
_NON_WORD = re.compile(r"[^0-9a-z]+")
_FILE_SUFFIX = re.compile(r"\.[A-Za-z0-9]{1,5}$")


@dataclass(frozen=True, slots=True)
class Mention:
    """Un documento nombrado: ``words[start:end]`` de la pregunta normalizada es su nombre."""

    doc_id: str
    start: int
    end: int


def normalize(text: str) -> str:
    """Minúsculas, sin acentos ni puntuación y con espacios simples."""
    folded = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(c for c in folded if not unicodedata.combining(c))
    return _NON_WORD.sub(" ", plain).strip()


def document_aliases(title: str, original_name: str, first_line: str = "") -> frozenset[str]:
    """Nombres normalizados con los que una pregunta puede referirse al documento."""
    stem = _FILE_SUFFIX.sub("", original_name.strip())
    heading = first_line.strip().lstrip("#").strip()
    if heading.endswith(_SENTENCE_END) or len(heading.split()) > MAX_HEADING_WORDS:
        heading = ""  # una oración del cuerpo no es el nombre del documento
    aliases = {normalize(raw) for raw in (clean_title(title), stem, heading) if raw}
    return frozenset(a for a in aliases if MIN_ALIAS_CHARS <= len(a) <= MAX_ALIAS_CHARS)


def _common_runs(words: Sequence[str], alias: Sequence[str]) -> list[tuple[int, int, int]]:
    """Secuencias de palabras seguidas comunes: ``(inicio en words, inicio en alias, largo)``,
    solo las que no se pueden extender (maximales)."""
    runs: list[tuple[int, int, int]] = []
    previous = [0] * (len(alias) + 1)
    for i, word in enumerate(words, 1):
        current = [0] * (len(alias) + 1)
        for j, other in enumerate(alias, 1):
            if word == other:
                current[j] = previous[j - 1] + 1
                extends = i < len(words) and j < len(alias) and words[i] == alias[j]
                if not extends:
                    runs.append((i - current[j], j - current[j], current[j]))
        previous = current
    return runs


def find_mentions(question: str, aliases: Mapping[str, Iterable[str]]) -> list[Mention]:
    """Documentos nombrados en la pregunta, en orden de aparición.

    Un nombre cuenta si aparece completo o, siendo largo, con al menos ``MIN_RUN_WORDS`` palabras
    seguidas, o 2 si abren un nombre largo. «rapto» suelto no nombra «El Rapto»: hace falta el
    nombre, no la palabra; y «la novia», a mitad de un título, tampoco nombra el documento.
    """
    words = normalize(question).split()
    found: list[Mention] = []
    for doc_id, names in aliases.items():
        best: Mention | None = None
        for name in names:
            tokens = name.split()
            for start, alias_start, length in _common_runs(words, tokens):
                chars = len(" ".join(words[start : start + length]))
                enough = length >= min(MIN_RUN_WORDS, len(tokens)) and chars >= MIN_ALIAS_CHARS
                long_title = len(tokens) >= MIN_TOKENS_FOR_PREFIX
                if not enough and long_title and length >= 2 and chars >= MIN_PREFIX_CHARS:
                    # el comienzo del nombre (sin su artículo) basta: «futuro hogar» abre el título
                    enough = alias_start == 0 or (alias_start == 1 and tokens[0] in _ARTICLES)
                if enough and (best is None or length > best.end - best.start):
                    best = Mention(doc_id, start, start + length)
        if best is not None:
            found.append(best)
    return sorted(found, key=lambda m: m.start)


def mentioned_documents(question: str, aliases: Mapping[str, Iterable[str]]) -> list[str]:
    """``doc_id`` de los documentos nombrados, en orden de aparición."""
    return [m.doc_id for m in find_mentions(question, aliases)]
