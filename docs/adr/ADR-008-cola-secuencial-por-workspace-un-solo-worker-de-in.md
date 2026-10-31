# ADR-008 — Cola secuencial por workspace: un solo worker de ingesta procesa un documento a la vez; el chat corre en paralelo en el servidor web

- **Estado:** aceptada (brief §7)
- **Fecha:** 2026-10-15

## Decisión

**Cola secuencial por workspace**: un solo *worker* de ingesta procesa un documento a la vez; el chat corre en paralelo en el servidor web. Un documento en revisión **no bloquea** la cola (su hilo queda interrumpido).

## Motivo

Requisito explícito; un único escritor simplifica la consistencia SQLite.

## Alternativa descartada

Procesamiento concurrente.
