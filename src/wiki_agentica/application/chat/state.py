"""Estado del grafo de chat (§18.2)."""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


def merge_evidence(
    left: dict[str, dict[str, Any]] | None, right: dict[str, dict[str, Any]] | None
) -> dict[str, dict[str, Any]]:
    """Unión por chunk_id; la evidencia completa (sección leída) gana al extracto."""
    merged = dict(left or {})
    for chunk_id, item in (right or {}).items():
        if chunk_id not in merged or item.get("full") or not merged[chunk_id].get("full"):
            merged[chunk_id] = item
    return merged


class ChatState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    workspace_id: str
    # Chat de un proyecto (ADR-038/040): se recarga en cada turno desde ``prepare``.
    project_id: str
    allowed_docs: list[str] | None  # documentos del proyecto; None = sin restricción
    project_context: dict[str, Any]  # nombre, tema, contexto, políticas y notas (orientan)
    strict_citations: bool  # bloquear respuestas sin citas válidas (guardarraíl)
    evidence: Annotated[dict[str, dict[str, Any]], merge_evidence]
    documents: list[dict[str, Any]]
    tool_steps: int
    repair_attempts: int
    turn_start: int
    answer: str
    citations: list[dict[str, Any]]
    unsupported_citations: list[str]
    evidence_insufficient: bool
    warnings: list[str]
    trace: list[dict[str, Any]]
    llm_error: str  # el LLM falló: se responde en modo sin LLM
