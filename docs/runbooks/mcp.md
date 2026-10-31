# Runbook — Servidor MCP de la wiki

## Arrancar

```bash
uv run wiki mcp                                   # stdio, workspace "default"
uv run wiki mcp -w otro                           # otro workspace por defecto
uv run wiki mcp --transport http --port 8765      # HTTP streamable en http://127.0.0.1:8765/mcp
```

## Conectar Claude Code

```bash
claude mcp add wiki -- uv run --directory /home/griott/griott/wiki_agentic wiki mcp
claude mcp list        # debe mostrar "wiki" conectado
```

En Claude Code, `/mcp` muestra el estado y las 7 herramientas.

## Prueba de aceptación (FASE2 · F2-E9)

Pregunta del dataset (`eval/datasets/base-v1.yaml`, q03):

> Usando la wiki, ¿cómo se dividía la noche en los tiempos de la Biblia según El Rapto? Cita los chunk_id.

Esperado: tres vigilias (9–12, 12–3, 3–6), citando `DOC-000001@v1#c0043`.

## Herramientas

| Herramienta | Uso |
|---|---|
| `search_knowledge(query, top_k, doc_ids, mode, workspace)` | Búsqueda BM25 con expansión por raíz; devuelve extractos con `chunk_id` y `section_id` |
| `read_passage(chunk_id, before, after, workspace)` | Texto íntegro del fragmento y sus vecinos |
| `get_section(doc_id, section_id, workspace)` | Sección completa (las largas llegan recortadas) |
| `get_document(doc_id, max_chars, workspace)` | Metadatos, outline e inicio |
| `get_related(doc_id, workspace)` | Relacionados y backlinks |
| `list_documents(workspace)` · `list_workspaces()` | Inventario |

## Problemas comunes

- **El cliente no conecta o ve JSON inválido:** algo está escribiendo en stdout. El CLI ya manda los logs a
  stderr; revisa que no haya `print` en código nuevo.
- **"No existe el workspace":** usa `list_workspaces` o arranca con `-w`.
