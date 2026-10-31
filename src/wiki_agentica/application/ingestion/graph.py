"""Grafo 1 — pipeline de ingesta (§11.4)."""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import RetryPolicy

from wiki_agentica.application.graph_timing import timed
from wiki_agentica.application.ingestion.deps import IngestionDeps
from wiki_agentica.application.ingestion.nodes import IngestionNodes
from wiki_agentica.application.ingestion.state import IngestionState
from wiki_agentica.application.ports.conversion import ConversionError


def _is_transient(exc: Exception) -> bool:
    return isinstance(exc, ConversionError) and exc.transient


def _continue_or_end(next_node: str) -> Any:
    def route(state: IngestionState) -> str:
        return END if state.get("outcome") == "end" else next_node

    return route


def _entry(state: IngestionState) -> str:
    """Una edición de la bóveda (F2-E4) entra por ``load_edit``; una subida, por ``register``."""
    return "load_edit" if state.get("kind") == "edit" else "register"


def _after_validate(state: IngestionState) -> str:
    return {"pass": "commit_corpus", "review": "review_gate"}.get(state["decision"], "quarantine")


def _after_review(state: IngestionState) -> str:
    return "commit_corpus" if state["decision"] == "pass" else "quarantine"


def _after_commit(state: IngestionState) -> str:
    return "quarantine" if state.get("commit_errors") else "chunk"


def build_ingestion_graph(
    deps: IngestionDeps, checkpointer: BaseCheckpointSaver[Any] | None
) -> CompiledStateGraph[IngestionState, None, IngestionState, IngestionState]:
    nodes = IngestionNodes(deps)
    cfg = deps.config
    builder = StateGraph(IngestionState)
    builder.add_node("register", timed("ingestion", "register", nodes.register))
    builder.add_node("load_edit", timed("ingestion", "load_edit", nodes.load_edit))
    builder.add_node(
        "convert",
        timed("ingestion", "convert", nodes.convert),
        retry_policy=RetryPolicy(
            max_attempts=cfg.convert_max_attempts,
            initial_interval=cfg.convert_initial_backoff_s,
            retry_on=_is_transient,
        ),
    )
    builder.add_node("normalize", timed("ingestion", "normalize", nodes.normalize))
    builder.add_node(
        "extract_reference", timed("ingestion", "extract_reference", nodes.extract_reference)
    )
    builder.add_node("validate", timed("ingestion", "validate", nodes.validate))
    builder.add_node("review_gate", timed("ingestion", "review_gate", nodes.review_gate))
    builder.add_node("quarantine", timed("ingestion", "quarantine", nodes.quarantine))
    builder.add_node("commit_corpus", timed("ingestion", "commit_corpus", nodes.commit_corpus))
    builder.add_node("chunk", timed("ingestion", "chunk", nodes.chunk))
    builder.add_node("index", timed("ingestion", "index", nodes.index))
    builder.add_node("publish", timed("ingestion", "publish", nodes.publish))

    builder.add_conditional_edges(START, _entry, ["register", "load_edit"])
    builder.add_conditional_edges(
        "load_edit", _continue_or_end("extract_reference"), ["extract_reference", END]
    )
    builder.add_conditional_edges("register", _continue_or_end("convert"), ["convert", END])
    builder.add_conditional_edges("convert", _continue_or_end("normalize"), ["normalize", END])
    builder.add_edge("normalize", "extract_reference")
    builder.add_edge("extract_reference", "validate")
    builder.add_conditional_edges(
        "validate", _after_validate, ["commit_corpus", "review_gate", "quarantine"]
    )
    builder.add_conditional_edges("review_gate", _after_review, ["commit_corpus", "quarantine"])
    builder.add_edge("quarantine", END)
    builder.add_conditional_edges("commit_corpus", _after_commit, ["chunk", "quarantine"])
    builder.add_edge("chunk", "index")
    builder.add_edge("index", "publish")
    builder.add_edge("publish", END)
    return builder.compile(checkpointer=checkpointer, name="ingestion")
