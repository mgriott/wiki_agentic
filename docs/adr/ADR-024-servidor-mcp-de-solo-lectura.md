# ADR-024 — Servidor MCP de solo lectura (SDK oficial `mcp` 2.x)

- **Estado:** aceptada
- **Fecha:** 2026-10-19
- **Contexto:** FASE2 · F2-E9

## Decisión

1. **Interfaz, no motor.** `adapters/inbound/mcp/server.py` expone las mismas consultas que usa el agente del
   chat (`QueryService`): `search_knowledge`, `read_passage`, `get_section`, `get_document`, `get_related`,
   `list_documents` y `list_workspaces`. BM25 sigue siendo el motor.
2. **Solo lectura**, con `read_only_hint=True` en todas las herramientas. Las instrucciones del servidor marcan el
   contenido como dato, no como instrucción.
3. **Workspace:** se fija al arrancar (`wiki mcp -w <ws>`) y cada herramienta acepta `workspace` opcional, que se
   valida contra el registro. Una llamada nunca mezcla workspaces.
4. **Transportes:** stdio (Claude Code y Claude Desktop) y HTTP *streamable* (`wiki mcp --transport http`).
5. **Dependencia nueva: `mcp>=2.3,<3`** (SDK oficial de Model Context Protocol, MIT). La mayoría de sus
   dependencias ya estaban en el proyecto (starlette, uvicorn, sse-starlette, pydantic, httpx2). Se descartó
   implementar el protocolo a mano por el costo de mantenerlo. En la 2.x, `FastMCP` pasó a llamarse `MCPServer`.
6. El CLI escribe sus logs en **stderr**: con stdio, cualquier byte en stdout que no sea del protocolo lo rompe.

## Pendiente

- Emitir los eventos `tool.call` y `retrieval.search` del contrato (ADR-019) cuando se apruebe e implemente F2-E2.
- Aceptación de FASE2 (Claude Code responde una pregunta del dataset citando `chunk_id` válidos): ver
  `docs/runbooks/mcp.md`.
