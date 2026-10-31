"""Servidor MCP (F2-E9) en memoria: mismas herramientas de consulta, solo lectura, por workspace."""

from __future__ import annotations

import json
from typing import Any

import pytest
from mcp.server.mcpserver import MCPServer

from tests.graphs.test_chat_graph import C0, C1, query  # noqa: F401 — fixture
from wiki_agentica.adapters.inbound.mcp.server import build_mcp_server
from wiki_agentica.application.chat.query import QueryService

WORKSPACES = {"default": "Default", "otro": "Otro"}


@pytest.fixture
def server(query: QueryService) -> MCPServer:  # noqa: F811
    return build_mcp_server(
        query,
        lambda ws: ws in WORKSPACES,
        lambda: [{"workspace_id": k, "name": v} for k, v in WORKSPACES.items()],
        "default",
    )


async def _call(server: MCPServer, name: str, **args: Any) -> Any:
    result = await server.call_tool(name, args)
    structured = getattr(result, "structured_content", None)
    if structured is not None and "result" in structured:  # listas: {"result": [...]}
        return structured["result"]
    return json.loads(result.content[0].text)  # type: ignore[union-attr]


async def test_tools_are_listed_read_only(server: MCPServer) -> None:
    tools = {t.name: t for t in await server.list_tools()}
    assert set(tools) == {
        "search_knowledge",
        "read_passage",
        "get_section",
        "get_document",
        "get_related",
        "get_overview",
        "list_documents",
        "list_workspaces",
    }
    assert all(t.annotations and t.annotations.read_only_hint for t in tools.values())
    assert "query" in tools["search_knowledge"].input_schema["properties"]


async def test_search_then_read_passage(server: MCPServer) -> None:
    hits = await _call(server, "search_knowledge", query="facturación")
    assert hits[0]["chunk_id"] == C0 and hits[0]["section_id"] == "s0001"
    passage = await _call(server, "read_passage", chunk_id=C0, after=1)
    assert [c["chunk_id"] for c in passage["chunks"]] == [C0, C1]


async def test_workspaces_are_isolated(server: MCPServer) -> None:
    hits = await _call(server, "search_knowledge", query="facturación", workspace="otro")
    assert {h["doc_id"] for h in hits} == {"DOC-000002"}
    workspaces = await _call(server, "list_workspaces")
    assert {"workspace_id": "default", "name": "Default", "default": True} in workspaces
    with pytest.raises(Exception, match="search_knowledge"):
        await server.call_tool("search_knowledge", {"query": "x", "workspace": "nope"})


async def test_search_filters(server: MCPServer) -> None:
    tools = {t.name: t for t in await server.list_tools()}
    props = tools["search_knowledge"].input_schema["properties"]
    assert {"formats", "classifications", "published_after", "published_before"} <= set(props)
    assert await _call(server, "search_knowledge", query="facturación", formats=["pdf"])
    assert await _call(server, "search_knowledge", query="facturación", formats=["xlsx"]) == []
    with pytest.raises(Exception, match="search_knowledge") as info:
        await server.call_tool("search_knowledge", {"query": "x", "formats": ["exe"]})
    assert "formato desconocido" in str(info.value.__cause__ or info.value)
