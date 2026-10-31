"""Métricas de recuperación (F2-E5a): puras y deterministas.

La relevancia se expresa por fragmento con un grado (2 = esencial, 1 = complementario). Una pieza
de evidencia *gold* puede caer en varios fragmentos (cita que cruza un límite de chunk); se cuenta
como recuperada si aparece cualquiera de ellos.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence

_SPACES = re.compile(r"\s+")


def normalize_quote(text: str) -> str:
    """Normaliza para anclar citas textuales: escapes de Markdown, espacios y mayúsculas."""
    return _SPACES.sub(" ", text.replace("\\_", "_").replace("\\", "")).strip().lower()


def first_relevant_rank(ranking: Sequence[str], relevant: Mapping[str, int]) -> int | None:
    return next((i for i, chunk_id in enumerate(ranking, 1) if chunk_id in relevant), None)


def recall_at(ranking: Sequence[str], evidence: Sequence[frozenset[str]], k: int) -> float:
    """Fracción de piezas de evidencia con al menos un fragmento en el top ``k``."""
    if not evidence:
        return 0.0
    top = set(ranking[:k])
    return sum(1 for chunks in evidence if chunks & top) / len(evidence)


def precision_at(ranking: Sequence[str], relevant: Mapping[str, int], k: int) -> float:
    return sum(1 for chunk_id in ranking[:k] if chunk_id in relevant) / k


def reciprocal_rank(ranking: Sequence[str], relevant: Mapping[str, int]) -> float:
    rank = first_relevant_rank(ranking, relevant)
    return 1.0 / rank if rank else 0.0


def ndcg_at(ranking: Sequence[str], relevant: Mapping[str, int], k: int) -> float:
    """nDCG@k con ganancia exponencial ``2^grado - 1``."""

    def dcg(grades: Sequence[int]) -> float:
        return sum((2.0**g - 1) / math.log2(i + 1) for i, g in enumerate(grades, 1))

    ideal = dcg(sorted(relevant.values(), reverse=True)[:k])
    if ideal == 0:
        return 0.0
    return dcg([relevant.get(chunk_id, 0) for chunk_id in ranking[:k]]) / ideal


def percentile(values: Sequence[float], p: float) -> float:
    """Percentil por interpolación lineal (``p`` en 0–100)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * p / 100
    low = math.floor(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)
