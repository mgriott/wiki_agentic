"""Mapa de páginas a partir de marcadores de salto de página en el Markdown (puro).

Docling Serve ≥ 1.37 admite ``md_page_break_placeholder``: insertamos un marcador propio entre
páginas, lo retiramos del Markdown canónico y guardamos dónde empieza cada página. Así cada
fragmento obtiene sus páginas por desplazamiento de caracteres (más robusto que emparejar
prefijos de texto contra el JSON, que queda como alternativa para hojas/diapositivas).
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass

PAGE_BREAK_MARKER = "<!-- wiki:page-break -->"
_MARKER_RE = re.compile(r"\n*[ \t]*" + re.escape(PAGE_BREAK_MARKER) + r"[ \t]*\n*")


@dataclass(frozen=True, slots=True)
class PageMap:
    """``starts[i]`` = desplazamiento donde empieza la página ``i + 1`` en el Markdown limpio."""

    starts: tuple[int, ...]

    @property
    def page_count(self) -> int:
        return len(self.starts)

    def page_at(self, offset: int) -> int:
        """Página (1-based) que contiene ``offset``. Páginas vacías se saltan."""
        if not self.starts:
            raise ValueError("PageMap vacío")
        return max(bisect_right(self.starts, offset), 1)

    def pages_for(self, start: int, end: int) -> tuple[int, ...]:
        """Páginas que abarca el rango ``[start, end)``."""
        if not self.starts or end <= start:
            return ()
        first, last = self.page_at(start), self.page_at(end - 1)
        return tuple(range(first, last + 1))


def split_page_markers(markdown: str) -> tuple[str, PageMap | None]:
    """Quita los marcadores y devuelve ``(markdown_limpio, mapa)``; ``None`` si no hay marcadores.

    Cada marcador (con las líneas en blanco que lo rodean) se reemplaza por un único párrafo en
    blanco, de modo que el resultado sigue normalizado si la entrada lo estaba.
    """
    if PAGE_BREAK_MARKER not in markdown:
        return markdown, None
    segments = _MARKER_RE.split(markdown)
    parts: list[str] = []
    starts: list[int] = []
    offset = 0
    for segment in segments:
        content = segment.strip("\n")
        if content and parts:
            offset += 2  # separador "\n\n"
        starts.append(offset)
        if content:
            parts.append(content)
            offset += len(content)
    text = "\n\n".join(parts)
    if text:
        text += "\n"
    return text, PageMap(tuple(starts))
