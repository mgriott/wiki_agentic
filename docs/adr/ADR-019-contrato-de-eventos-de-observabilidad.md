# ADR-019 — Contrato común de eventos de observabilidad

- **Estado:** aceptada (aprobada por el usuario el 2026-10-19; implementada en F2-E2)
- **Fecha:** 2026-10-19

## Contexto

La auditoría (`docs/observabilidad/auditoria.md`) muestra que hoy hay solo 3 eventos de `structlog`, ninguna
correlación (`request_id`/`run_id`) y ninguna duración. Lo que se puede saber del chat sale de los checkpoints
o del modo `--debug`. La evaluación (F2-E5b) necesita saber, por pregunta, qué se recuperó, qué llegó al LLM
y qué se citó.

## Decisión

Adoptar el contrato de `docs/observabilidad/contrato.md` (v1):

1. Campos comunes con correlación por `request_id` → `run_id` → `thread_id`/`job_id`, propagados con `contextvars`.
2. Un catálogo cerrado de eventos con nombres estables; los nuevos se agregan aquí.
3. Sin contenido por defecto (`WIKI_TRACE_CONTENT=off`); el texto solo en la traza protegida local.
4. SSE, la tabla `events` y `--debug` como vistas, no como fuentes paralelas.
5. Un puerto `Telemetry` en `application/ports`; los nodos no conocen la tecnología (F2-E2).

## Consecuencias

- Los eventos `debug_*` (ADR-018) se mantienen como vista hasta migrar el frontend.
- Los clientes SSE actuales no cambian: los eventos `tool_call`, `tool_result` y `final` se conservan.

## Implementación (F2-E2)

- `application/telemetry.py`: `bind` (contextvars), `span`, `emit`, `ref`, catálogo de `error_code`, acumulador
  por ejecución. `application/graph_timing.py` mide cada nodo de ambos grafos (`graph.node`).
- Eventos emitidos: `http.request`, `graph.run`, `graph.node`, `tool.call`, `retrieval.search`, `retrieval.read`,
  `context.assemble`, `context.truncate`, `llm.call`, `citation.verify`, `chat.answer`, `docling.convert`,
  `index.publish`. `ingest.transition` sigue siendo la tabla `events` del registro (§7 del contrato).
- `sqlite.op` no se emite: la latencia de SQLite ya está dentro de `retrieval.*` e `index.publish`.
- **Retención de conversaciones (decisión del usuario):** los hilos del chat sin actividad en
  `WIKI_CHAT_RETENTION_DAYS` (30) se borran de los checkpoints al arrancar; los hilos de ingesta (`JOB-*`)
  nunca se tocan.
- Vistas: `wiki trace [KEY]`, `GET /api/v1/runs`, `GET /api/v1/runs/{key}`; `ask` muestra el `run_id`.
