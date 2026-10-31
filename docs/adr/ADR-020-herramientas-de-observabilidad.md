# ADR-020 — Herramientas de observabilidad

- **Estado:** aceptada (aprobada por el usuario el 2026-10-19; implementada en F2-E2)
- **Fecha:** 2026-10-19

## Criterio

Para cada herramienta: qué pregunta de la auditoría resuelve que no resuelva algo ya existente, su costo
operativo y su riesgo de privacidad.

## Decisión

| Herramienta | Decisión | Motivo |
|---|---|---|
| `structlog` | **Se mantiene** | Ya existe y está configurado con `merge_contextvars`; falta usarlo |
| Almacén local de trazas | **Sí: `data/db/telemetry.sqlite`** | Consultable (por `run_id`, `thread_id` o evento) para `wiki trace` y la evaluación; separado del índice y del registro (ADR-005). JSONL rotado se descarta porque obliga a escanear archivos para consultar |
| OpenTelemetry | **No por ahora** | Ninguna pregunta de la auditoría lo necesita (un solo proceso, sin servicios distribuidos). El contrato reserva `trace_id`/`span_id` para adoptarlo sin reescribir |
| Prometheus + Grafana | **Diferido a F2-E8** | Solo la pregunta de "evolución" lo requiere, y se puede responder primero con agregados sobre el almacén local |
| Jaeger / Collector | **No** | Depende de OpenTelemetry |
| LangSmith | **No** | Saca datos del equipo; el visor local cubre la inspección del grafo |

## Consecuencias

- F2-E2 no agrega dependencias: `sqlite3` (biblioteca estándar) y `structlog` (existente).
- Los volcados JSONL de ADR-018 migran al almacén SQLite.
