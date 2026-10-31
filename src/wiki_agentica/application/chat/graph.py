"""Grafo 2 — chat agéntico (§18.2), con verificación determinista de citas."""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from wiki_agentica.application.chat.nodes import ChatDeps, ChatNodes
from wiki_agentica.application.chat.state import ChatState
from wiki_agentica.application.graph_timing import timed


def build_chat_graph(
    deps: ChatDeps, checkpointer: BaseCheckpointSaver[Any] | None
) -> CompiledStateGraph[ChatState, None, ChatState, ChatState]:
    nodes = ChatNodes(deps)
    builder = StateGraph(ChatState)
    builder.add_node("prepare", timed("chat", "prepare", nodes.prepare))
    builder.add_node("respond_empty", timed("chat", "respond_empty", nodes.respond_empty))
    builder.add_node("retrieve_only", timed("chat", "retrieve_only", nodes.retrieve_only))
    builder.add_node("prefetch", timed("chat", "prefetch", nodes.prefetch))
    builder.add_node("agent", timed("chat", "agent", nodes.agent))
    builder.add_node("tools", timed("chat", "tools", nodes.tools))
    builder.add_node("force_answer", timed("chat", "force_answer", nodes.force_answer))
    builder.add_node("verify_citations", timed("chat", "verify_citations", nodes.verify_citations))
    builder.add_node("finalize", timed("chat", "finalize", nodes.finalize))

    builder.add_edge(START, "prepare")
    builder.add_conditional_edges(
        "prepare", nodes.route_prepare, ["respond_empty", "prefetch", "agent", "retrieve_only"]
    )
    builder.add_edge("prefetch", "agent")
    builder.add_edge("respond_empty", END)
    builder.add_edge("retrieve_only", "finalize")
    builder.add_conditional_edges(
        "agent", nodes.route_agent, ["tools", "force_answer", "verify_citations", "retrieve_only"]
    )
    builder.add_edge("tools", "agent")
    builder.add_conditional_edges(
        "force_answer", nodes.route_force_answer, ["verify_citations", "retrieve_only"]
    )
    builder.add_conditional_edges("verify_citations", nodes.route_verify, ["agent", "finalize"])
    builder.add_edge("finalize", END)
    return builder.compile(checkpointer=checkpointer, name="chat")
