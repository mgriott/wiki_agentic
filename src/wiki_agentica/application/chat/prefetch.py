"""Qué lee la búsqueda previa del chat (ADR-025, ADR-030). Puro: lo comparten el nodo ``prefetch``
y ``wiki eval --delivery``, así que la evaluación mide exactamente lo que recibe el modelo."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


def most_cited(summary: Mapping[str, Any]) -> list[str]:
    """Fragmentos que cita un resumen, del más citado al menos (a igual cuenta, por aparición)."""
    text = str(summary.get("summary", ""))
    cited = list(summary.get("read_to_cite", []))
    return sorted(cited, key=lambda c: (-text.count(c), cited.index(c)))


def plan_reads(
    ranked: Sequence[str],
    summaries: Sequence[Mapping[str, Any]],
    n_reads: int,
    n_extra: int = 2,
) -> tuple[list[str], list[str]]:
    """``(lecturas BM25, lecturas de las fichas)``. Las fichas AÑADEN lecturas (los fragmentos que
    más cita la ficha más específica, el pasaje si lo hay) en vez de desplazar las de BM25: una
    pregunta puntual no pierde evidencia y una amplia recibe el texto que sostiene la tesis."""
    reads = list(ranked[:n_reads])
    if not summaries:
        return reads, []
    specific = next((s for s in summaries if s.get("level") != "document"), summaries[0])
    extra = [c for c in most_cited(specific) if c not in reads][:n_extra]
    return reads, extra
