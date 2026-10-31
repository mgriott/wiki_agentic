"""Medición de nodos de LangGraph (``graph.node``, F2-E2) sin tocar la lógica de cada nodo."""

from __future__ import annotations

import functools
import time
from collections.abc import Awaitable, Callable
from typing import Any, cast

from langgraph.errors import GraphInterrupt

from wiki_agentica.application import telemetry


def timed[N: Callable[..., Awaitable[dict[str, Any]]]](graph: str, name: str, node: N) -> N:
    @functools.wraps(node)
    async def wrapper(state: Any) -> dict[str, Any]:
        started = time.perf_counter()
        status = "ok"
        fields: dict[str, Any] = {}
        try:
            return await node(state)
        except GraphInterrupt:  # pausa para revisión humana: no es un error
            status, fields = "ok", {"interrupted": True}
            raise
        except Exception as exc:
            status = "infra_error"
            fields = {"error_type": type(exc).__name__, "error_code": telemetry.error_code(exc)}
            raise
        finally:
            telemetry.emit(
                "graph.node",
                status=status,
                duration_ms=(time.perf_counter() - started) * 1000,
                component=f"graph.{graph}",
                graph=graph,
                node=name,
                **fields,
            )

    return cast(N, wrapper)
