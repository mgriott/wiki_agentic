"""Chequeo del reranker para ``wiki doctor`` (solo si ``WIKI_RERANK`` está activo)."""

from __future__ import annotations

import time

from wiki_agentica.application.diagnostics import CheckResult, CheckStatus
from wiki_agentica.application.ports import Reranker


def check_reranker(reranker: Reranker) -> CheckResult:
    name = "reranker"
    started = time.perf_counter()
    try:
        good, bad = reranker.score(
            "¿cuál fue el margen operativo?",
            ["El margen operativo fue del 18 por ciento.", "Las rutas de transporte cambiaron."],
        )
    except Exception as exc:
        return CheckResult(name, CheckStatus.ERROR, f"{reranker.name}: {exc}")
    ms = (time.perf_counter() - started) * 1000
    if good <= bad:
        return CheckResult(name, CheckStatus.WARN, f"{reranker.name}: ordena mal un par de prueba")
    return CheckResult(name, CheckStatus.OK, f"{reranker.name} cargado ({ms:.0f} ms)")
