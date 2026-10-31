"""Ediciones manuales del cuerpo canónico (F2-E4, ADR-022). Puro.

Una edición en Obsidian desplaza el texto: los inicios de página (``page_starts``, ADR-017) se
reubican alineando el texto anterior con el nuevo por líneas, para que las citas sigan apuntando a
la página correcta del original.
"""

from __future__ import annotations

import difflib
from bisect import bisect_right
from collections.abc import Sequence
from itertools import accumulate

MAX_DIFF_LINES = 2000


def _line_starts(lines: Sequence[str]) -> list[int]:
    return [0, *accumulate(len(line) for line in lines)]


def remap_offsets(old: str, new: str, offsets: Sequence[int]) -> list[int]:
    """Lleva cada desplazamiento de ``old`` a ``new``. Dentro de un tramo sin cambios el mapeo es
    exacto; dentro de un tramo editado cae al comienzo del reemplazo (acotado a su largo).
    El resultado es no decreciente, como exige ``PageMap``."""
    a, b = old.splitlines(keepends=True), new.splitlines(keepends=True)
    a_pos, b_pos = _line_starts(a), _line_starts(b)
    opcodes = difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    a_starts = [a_pos[i1] for _, i1, _, _, _ in opcodes]
    out: list[int] = []
    for offset in offsets:
        if offset <= 0:
            mapped = 0  # la primera página siempre empieza al principio
        elif offset >= len(old) or not opcodes:
            mapped = len(new) if offset >= len(old) else min(offset, len(new))
        else:
            tag, i1, _, j1, j2 = opcodes[max(bisect_right(a_starts, offset) - 1, 0)]
            delta = offset - a_pos[i1]
            if tag == "equal":
                mapped = b_pos[j1] + delta
            else:
                mapped = b_pos[j1] + min(delta, b_pos[j2] - b_pos[j1])
        out.append(max(mapped, out[-1]) if out else mapped)
    return out


def unified_diff(old: str, new: str, name: str) -> str:
    """Diff unificado (acotado) para auditar la edición."""
    lines = list(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=f"{name} (publicado)",
            tofile=f"{name} (editado)",
        )
    )
    if len(lines) > MAX_DIFF_LINES:
        lines = [*lines[:MAX_DIFF_LINES], f"… [{len(lines) - MAX_DIFF_LINES} líneas más]\n"]
    return "".join(lines)
