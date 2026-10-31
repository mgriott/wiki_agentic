# Auditoría de observabilidad (F2-E1, tarea 1) — 2026-10-19

Inventario de lo que **realmente** se registra hoy, verificado contra el código (`grep`) y los datos locales.

## 1. Inventario

### Logs `structlog`

Configuración: `bootstrap/logging.py` (JSON, `merge_contextvars`, nivel y marca de tiempo ISO). Pero en todo
`src/` hay **solo 3 eventos**:

| Evento | Módulo | Campos |
|---|---|---|
| `ingest.done` | `application/worker.py` | `job_id`, `state` |
| `ingest.crash` | `application/worker.py` | `job_id` + traza de la excepción |
| `llm.unavailable` | `bootstrap/container.py` | `provider`, `error` |

No se usa `bind_contextvars` en ningún lado, así que **no hay correlación** (`request_id`, `thread_id`) en los logs.

### Tabla `events` del registro (`data/db/registry.sqlite`)

`(id, job_id, ts, state, message, data JSON)`: una fila por transición de la ingesta. Hoy hay 30 filas. Ejemplo:

```text
PUBLISHED  Publicado: «El Quinto Sello»  {"doc_id": "DOC-000003", "version": 1, "chunks": 104, "verification": "verified"}
INDEXED    Indexado (BM25)               {"chunks": 104, "relations": ["lexical_similarity:DOC-000001"]}
```

Es la mejor fuente actual para la ingesta: orden, estado y datos de dominio. No guarda duraciones por etapa (se
pueden deducir de `ts` consecutivos). El YAML *sidecar* guarda `submitted_at` y `converted_at` de Docling.

### Eventos SSE

| Flujo | Eventos |
|---|---|
| Ingesta (`/jobs/{id}/events`) | `job` (= fila de `events`), `end` |
| Chat (`POST /chat`) | `thread`, `node`, `tool_call`, `tool_result` (nombre, estado, n.º de evidencias), `token`, `retry`, `final`, `error` |
| Chat con `"debug": true` | además `debug_run_config`, `debug_llm_input`, `debug_tool_result`, `debug_llm_output` (ADR-018) |

Los eventos SSE **no se persisten**, salvo los de depuración en `data/traces/*.jsonl` (ADR-018).

### `/health` y `wiki doctor`

Mismos chequeos: `data_dir`, `sqlite_fts5`, `poppler`, `docling_serve` (`/health` + `/version`) y `llm` (sondeo
real desde ADR-018). `/health` agrega el estado de los *workers* (cola, trabajo actual).

### LangGraph

- Checkpoints de ambos grafos en `data/db/checkpoints.sqlite`: estado completo por `thread_id` (mensajes,
  evidencia y `trace` del chat). Sirve para reconstruir **qué** pasó, pero no **cuánto tardó**.
- `ChatState.trace`: lista `{tool, args, status, evidence}` por herramienta, devuelta en `final`.
- No se usan *callbacks* ni LangSmith.

### Otros

- **No hay *middleware* HTTP**: no hay `request_id` ni log de peticiones (solo el log de acceso de uvicorn).
- La única medición de tiempo es el *timeout* de sondeo de Docling (`time.monotonic`) y, desde F2-E5a, la
  latencia de búsqueda en `wiki eval`.

## 2. ¿Se puede responder hoy cada pregunta?

| Pregunta | ¿Hoy? | Con qué dato | Qué falta |
|---|---|---|---|
| ¿Qué ocurrió en una ejecución, en orden? | Ingesta: **sí**. Chat: **parcial** | Tabla `events`; checkpoints; volcado `--debug` | Chat sin `debug`: solo el `trace` resumido |
| ¿Cuánto tardó cada etapa? | **No** | `ts` de `events` (deducible, ingesta) | Duración por nodo, herramienta, LLM y búsqueda |
| ¿Qué herramientas se ejecutaron y con qué resultado? | **Sí** | `ChatState.trace`, SSE `tool_result` | Persistencia fuera del checkpoint |
| ¿Qué recuperó BM25 y con qué puntuación? | **Solo con `--debug`** | `debug_tool_result.content` incluye `score` | Evento `retrieval.search` sin contenido, siempre |
| ¿Qué evidencia recibió el LLM y cuál usó? | **Solo con `--debug`** | `debug_llm_input`, `final.citations`, `dropped_chunk_ids` | Registro `chat.answer` con recuperados, entregados, recortados y citados |
| ¿Errores, reintentos, *timeouts*, fallas de dependencias? | **Parcial** | `ingest.crash`, estado `FAILED` y `data` en `events`, SSE `retry`/`error`, `warnings` | Catálogo de `error_code`; reintentos de Docling y del LLM (429) no se registran |
| ¿Cómo evolucionan rendimiento y estabilidad? | **No** | — | Series temporales (F2-E8, condicionado) o agregados sobre el almacén local |

## 3. Duplicaciones

- `ChatState.trace` y los eventos SSE `tool_call` + `tool_result` describen lo mismo.
- La tabla `events` y el SSE de ingesta son la misma fuente (bien: el SSE es una vista).
- `debug_tool_result` repite el resultado que ya está en el `ToolMessage` del checkpoint, pero agrega el tamaño antes
  y después del recorte, que no existe en otro lado.

El contrato debe tener **una sola fuente** por hecho, con el SSE y `--debug` como vistas.

## 4. Datos sensibles que se registran hoy

| Dónde | Qué | Riesgo |
|---|---|---|
| `data/db/checkpoints.sqlite` | Preguntas, respuestas y resultados de herramientas con texto de documentos, sin retención | El mayor: crece sin límite y contiene todo el contenido del chat |
| `data/traces/*.jsonl` | Contexto completo enviado al LLM | Acotado: solo con `debug`, retención de 7 días (ADR-018) |
| `llm.unavailable` | `str(exc)` del proveedor | Bajo: los SDK no incluyen la clave en el mensaje (sin verificar formalmente) |
| Tabla `events` | Nombres de archivo y títulos | Bajo |
| Proveedor externo (Groq) | Preguntas y fragmentos | **Salen del equipo** cuando el proveedor no es local (P8) |

No se encontraron secretos escritos en logs ni volcados: las claves son `SecretStr` y no se emiten en `debug_run_config`.

## 5. Conclusiones para el contrato

1. Lo más urgente para la evaluación es **`retrieval.search` y `chat.answer` siempre activos, sin contenido**
   (identificadores, puntuaciones y tamaños), y la vista con contenido solo en modo protegido.
2. La correlación necesita un `run_id` por ejecución del grafo y `bind_contextvars` (ya está `merge_contextvars`).
3. La retención de los checkpoints del chat es una decisión pendiente (no estaba en el plan de FASE2).
4. No hace falta infraestructura nueva para nada de lo anterior: alcanza con `structlog` y un almacén local.
