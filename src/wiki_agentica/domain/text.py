"""Utilidades de texto puras compartidas por normalización, fidelidad y búsqueda."""

from __future__ import annotations

import re
import unicodedata

IMAGE_PLACEHOLDER = "<!-- image -->"

_HYPHEN_BREAK_RE = re.compile(r"(\w)-\n(\w)")
_WS_RE = re.compile(r"\s+")


def fold(text: str) -> str:
    """Minúsculas + NFKD sin diacríticos (``Información`` → ``informacion``, ``ﬁ`` → ``fi``)."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def join_hyphenated_breaks(text: str) -> str:
    """Une palabras cortadas a final de línea (``informa-\\nción``), típico de ``pdftotext``."""
    return _HYPHEN_BREAK_RE.sub(r"\1\2", text)


def collapse_whitespace(text: str) -> str:
    return _WS_RE.sub(" ", text).strip()


def words(text: str) -> list[str]:
    return re.findall(r"\w+", text)
