"""Ventanas de texto para la búsqueda semántica (ADR-031). Pura y determinista.

Un fragmento de ~1 800 caracteres diluye la idea en un solo vector. Se vectorizan ventanas más
pequeñas de oraciones y la búsqueda toma la mejor de cada fragmento: el fragmento sigue siendo la
unidad que se cita; solo cambia lo que se compara con la pregunta.
"""

from __future__ import annotations

import re

_SENTENCE_END_RE = re.compile(r"(?<=[.!?…:;])\s+")
_MIN_TAIL_CHARS = 100  # una cola más corta se une a la ventana anterior en vez de ir sola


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
