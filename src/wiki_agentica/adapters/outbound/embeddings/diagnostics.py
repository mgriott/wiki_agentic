"""Chequeo del embedder para ``wiki doctor`` (solo si ``WIKI_SEARCH_MODE=hybrid``)."""

from __future__ import annotations

import time
from collections.abc import Callable

from wiki_agentica.application.diagnostics import CheckResult, CheckStatus
from wiki_agentica.application.ports import Embedder


def check_embedder(embedder: Embedder) -> CheckResult:
    name = "embedder"
    started = time.perf_counter()
    try:
        (query,) = embedder.embed_queries(["¿cuál fue el margen operativo?"])
        near, far = embedder.embed_passages(
            ["El margen operativo fue del 18 por ciento.", "Las rutas de transporte cambiaron."]
        )
    except Exception as exc:
        return CheckResult(name, CheckStatus.ERROR, f"{embedder.name}: {exc}")
    ms = (time.perf_counter() - started) * 1000
    if len(query) != embedder.dim:
        return CheckResult(
            name, CheckStatus.WARN, f"{embedder.name}: dimensión {len(query)} ≠ {embedder.dim}"
        )
    if sum(a * b for a, b in zip(query, near, strict=True)) <= sum(
        a * b for a, b in zip(query, far, strict=True)
    ):
        return CheckResult(name, CheckStatus.WARN, f"{embedder.name}: ordena mal un par de prueba")
    return CheckResult(name, CheckStatus.OK, f"{embedder.name} cargado ({ms:.0f} ms)")


def check_vectors(count_missing: Callable[[], int]) -> CheckResult:
    """Fragmentos publicados sin vectores (el embedder falló al publicar): la búsqueda semántica
    no los ve hasta que ``wiki reindex`` los complete."""
    name = "vectors"
    try:
        missing = count_missing()
    except Exception as exc:
        return CheckResult(name, CheckStatus.WARN, f"no se pudieron contar los vectores: {exc}")
    if missing:
        return CheckResult(
            name,
            CheckStatus.WARN,
            f"{missing} fragmentos sin vectores: correr `wiki reindex`",
        )
    return CheckResult(name, CheckStatus.OK, "todos los fragmentos tienen vectores")
