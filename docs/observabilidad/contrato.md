# Contrato de eventos de observabilidad (F2-E1, tarea 2) — versión 1

Estado: **aprobado** por el usuario el 2026-10-19 (ADR-019) e implementado en F2-E2. Base: `docs/observabilidad/auditoria.md`.

## 1. Principios

- **Una fuente por hecho.** Cada hecho se emite una vez, como evento del contrato. El SSE del chat, la tabla
  `events` de la ingesta y `wiki ask --debug` pasan a ser **vistas** de estos eventos.
- **Sin contenido por defecto.** Se registran identificadores, tamaños, puntuaciones y duraciones. El texto
  (pregunta, prompt, fragmentos, respuesta) solo existe en la **traza protegida** local.
- **No bloquea.** Si el almacén de trazas falla, el chat y la ingesta siguen (cola acotada; se descarta con advertencia).
- **Versionado.** Cada evento lleva `v` (versión del contrato). Agregar un campo no la cambia; quitar o
  renombrar uno sí.

## 2. Campos comunes

| Campo | Obligatorio | Origen |
|---|---|---|
| `event` | sí | Nombre del catálogo (§3) |
| `v` | sí | Versión del contrato (`1`) |
| `ts` | sí | ISO 8601 UTC, inicio del evento |
| `duration_ms` | en eventos con duración | Reloj monotónico |
| `status` | sí | `ok` · `functional_error` · `infra_error` · `timeout` · `cancelled` |
| `request_id` | si hay HTTP | *Middleware*: toma `X-Request-ID` entrante o genera uno; se devuelve en la respuesta |
| `trace_id` | sí | `= request_id`, o `run_id` si no hay HTTP (CLI). Se reemplaza por el de OpenTelemetry solo si se adopta (ADR-020) |
| `run_id` | dentro de un grafo | `RUN-<ULID>`, uno por ejecución de un grafo (un turno de chat o un intento de ingesta) |
| `thread_id` | chat | Conversación |
| `job_id`, `workspace_id`, `doc_id` | si aplican | Dominio |
| `component` | sí | Por ejemplo `retrieval.fts5`, `llm.groq`, `docling.serve`, `graph.chat` |
| `error_type`, `error_code` | si `status ≠ ok` | Clase de la excepción y código del catálogo (§5) |

La propagación se hace con `structlog.contextvars.bind_contextvars` (ya está configurado `merge_contextvars`).

## 3. Catálogo

| Evento | Dónde se emite | Campos propios (sin contenido) |
|---|---|---|
| `http.request` | *Middleware* | `method`, `route` (plantilla, no la URL), `status_code` |
| `graph.run` | Servicio de chat y *runner* de ingesta | `graph` (`chat`/`ingestion`), `steps`, `outcome` |
| `graph.node` | Envoltorio de nodos | `graph`, `node`, `attempt` |
| `tool.call` | Nodo `tools` | `tool`, `args_ref` (hash de los argumentos), `evidence_count` |
| `retrieval.search` | `QueryService.search_knowledge` | `strategy`, `params` (`top_k`, `mode`, `weights`, `doc_ids`), `query_ref`, `returned`, `results[{chunk_id, doc_id, score, rank}]` |
| `retrieval.read` | `get_section` y `get_document` | `doc_id`, `section_id`, `chunk_ids`, `chars` |
| `context.assemble` | Antes de cada llamada al LLM | `chars` y `est_tokens` totales y por componente (`system`, `history`, `turn`, `tool_results`), `context_window` |
| `context.truncate` | `fit_result`, `compact_turn` | `cause` (`max_tool_chars` · `compact_turn` · `context_window`), `before_chars`, `after_chars`, `dropped_chunk_ids` |
| `llm.call` | `_invoke` | `provider`, `model`, `attempt`, `input_tokens` y `output_tokens` (si el proveedor los entrega), `tool_calls` (nombres) |
| `docling.convert` | Cliente Docling | `endpoint`, `task_id`, `polls`, `submitted_at`, `converted_at`, `pages` |
| `native.convert` | Conversión nativa MD/TXT/CSV (ADR-026) | `endpoint` (`native`), `submitted_at`, `converted_at` |
| `sqlite.op` | Solo operaciones relevantes: `publish`, `reindex` | `db`, `op`, `rows` |
| `ingest.transition` | Grafo de ingesta (hoy: tabla `events`) | `from_state`, `to_state`, `trigger` (`upload` · `retry` · `edit`) |
| `index.publish` | Publicación | `doc_id`, `version`, `chunks`, `replaced_version` |
| `citation.verify` | `verify_citations` | `cited`, `unsupported`, `repair_attempt` |
| `chat.answer` | `finalize` | ver §4 |

## 4. Registro de respuesta (`chat.answer`)

```json
{
  "event": "chat.answer", "v": 1, "run_id": "RUN-…", "thread_id": "…", "workspace_id": "default",
  "provider": "groq", "model": "openai/gpt-oss-120b",
  "limits": {"context_window": null, "max_steps": 6, "max_tool_chars": 6000, "max_turn_chars": 14000},
  "queries": ["q:3f9a…", "q:81c2…"],
  "chunks": {"retrieved": ["…"], "delivered": ["…"], "truncated": ["…"], "read_full": ["…"], "cited": ["…"]},
  "citations": {"verified": 2, "unverified": 0, "unsupported": []},
  "evidence_insufficient": false, "uncited_answer": false,
  "steps": 4, "budget_exhausted": false, "llm_fallback": false,
  "duration_ms": 18234, "status": "ok"
}
```

`delivered` = fragmentos cuyo texto llegó al LLM después de los recortes. Es la base del fallo **D**.

## 5. Catálogo de errores (`error_code`)

| Código | Causa |
|---|---|
| `LLM_UNAVAILABLE` | Conexión rechazada o cortada (incluye OOM de Ollama) |
| `LLM_TIMEOUT` | Tiempo agotado |
| `LLM_RATE_LIMIT` | HTTP 429 |
| `LLM_BAD_OUTPUT` | Salida no interpretable (`tool_use_failed`) |
| `LLM_CONTEXT_OVERFLOW` | El prompt estimado excede la ventana |
| `DOCLING_UNAVAILABLE` · `DOCLING_TIMEOUT` · `DOCLING_FAILED` | Conversión |
| `FTS_QUERY_SYNTAX` | Consulta FTS5 inválida |
| `TOOL_BAD_ARGS` · `TOOL_UNKNOWN` · `TOOL_NOT_FOUND` | Herramienta del agente (p. ej., una sección inexistente) |
| `FIDELITY_BELOW_THRESHOLD` | Validación |

## 6. Privacidad y retención

| Modo (`WIKI_TRACE_CONTENT`) | Qué se guarda | Retención |
|---|---|---|
| `off` (por defecto) | Eventos del contrato, sin texto | `WIKI_TRACE_RETENTION_DAYS` para el detalle; agregados sin límite |
| `local` | Además, el texto completo (pregunta, contexto, resultados, respuesta) | Corta: 7 días por defecto |

- `query_ref` y `args_ref` son `sha256` truncados con una sal local, para poder agrupar consultas iguales sin guardarlas.
- Los secretos se redactan siempre antes de escribir: claves conocidas (`SecretStr`) y patrones (`gsk_…`, `sk-…`, `Bearer …`).
- Ningún exportador externo está activo por defecto.
- **Retención de conversaciones:** 30 días sin actividad (`WIKI_CHAT_RETENTION_DAYS`), decisión del usuario.

## 7. Cómo se absorbe lo existente

| Hoy | Con el contrato |
|---|---|
| `debug_run_config` | Campos de `graph.run` y `chat.answer` |
| `debug_llm_input` | `context.assemble` + contenido en modo `local` |
| `debug_tool_result` | `tool.call` + `retrieval.*` + `context.truncate` |
| `debug_llm_output` | `llm.call` + contenido en modo `local` |
| `data/traces/*.jsonl` | Almacén local de trazas (ADR-020) |
| SSE `tool_call` / `tool_result` / `node` | Vista en vivo de `tool.call` y `graph.node` |
| Tabla `events` | Se mantiene como fuente de `ingest.transition` (ya es el registro durable) |
