"""Ventanas de texto para la búsqueda semántica (ADR-031). Pura y determinista.

Un fragmento de ~1 800 caracteres diluye la idea en un solo vector. Se vectorizan ventanas más
pequeñas de oraciones y la búsqueda toma la mejor de cada fragmento: el fragmento sigue siendo la
unidad que se cita; solo cambia lo que se compara con la pregunta.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from wiki_agentica.domain.markdown import clean_title
from wiki_agentica.domain.text import fold

_SENTENCE_END_RE = re.compile(r"(?<=[.!?…:;])\s+")
_MIN_TAIL_CHARS = 100  # una cola más corta se une a la ventana anterior en vez de ir sola


_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)


def focus_window(text: str, terms: Sequence[str], max_chars: int) -> str:
    """La ventana de ``text`` que más se parece a la consulta, para el cross-encoder.

    ``terms`` son raíces ya sin tildes (``query_terms``). Una ventana puntúa por cuántos términos
    distintos tiene (por prefijo de palabra); a igual puntaje gana la primera. Un texto que cabe
    entero, o sin términos, se devuelve como está (con ``max_chars <= 0`` nunca se recorta)."""
    windows = split_windows(text, max_chars)
    if len(windows) <= 1 or not terms:
        return text if len(windows) <= 1 else windows[0]

    def score(window: str) -> int:
        words = [fold(w) for w in _WORD_RE.findall(window)]
        return sum(any(w.startswith(term) for w in words) for term in terms)

    return max(windows, key=lambda w: (score(w), -windows.index(w)))


def split_windows(text: str, max_chars: int, overlap_sentences: int = 1) -> list[str]:
    """Ventanas de oraciones de al menos ``max_chars`` caracteres (salvo la última), con
    ``overlap_sentences`` oraciones compartidas entre ventanas consecutivas. ``max_chars <= 0``
    o un texto corto devuelven el texto entero como única ventana."""
    flat = " ".join(text.split())
    if max_chars <= 0 or len(flat) <= max_chars:
        return [flat] if flat else []
    windows: list[str] = []
    current: list[str] = []
    fresh: list[str] = []  # oraciones nuevas desde la última ventana (sin las compartidas)
    for sentence in _SENTENCE_END_RE.split(flat):
        current.append(sentence)
        fresh.append(sentence)
        if sum(len(s) for s in current) >= max_chars:
            windows.append(" ".join(current))
            current = current[-overlap_sentences:] if overlap_sentences else []
            fresh = []
    if fresh:  # nada del texto se pierde: la cola corta se une a la última ventana
        if windows and sum(len(s) for s in current) <= _MIN_TAIL_CHARS:
            windows[-1] = " ".join([windows[-1], *fresh])
        else:
            windows.append(" ".join(current))
    return windows


_CONTEXT_MAX_CHARS = 200  # el contexto orienta; no debe pesar más que la ventana (~600 car.)


def window_context(title: str, heading_path: Sequence[str]) -> str:
    """«Título > Sección» que se antepone a una ventana antes de vectorizarla (ADR-036).

    BM25 ya tiene título y encabezados como columnas; el vector solo veía el texto de la ventana y
    no sabía de qué documento ni sección era. Los encabezados que repiten el título (PDF con el
    título en varias líneas) se omiten. Solo afecta al vector: el fragmento citado no cambia."""
    head = clean_title(title)
    parts = [head] if head else []
    seen = {fold(head)}
    for heading in heading_path:
        cleaned = clean_title(heading)
        if cleaned and fold(cleaned) not in seen:
            seen.add(fold(cleaned))
            parts.append(cleaned)
    return " > ".join(parts)[:_CONTEXT_MAX_CHARS]


def with_context(window: str, context: str) -> str:
    """La ventana precedida de su contexto (sin cambios si no hay contexto)."""
    return f"{context}\n{window}" if context else window
