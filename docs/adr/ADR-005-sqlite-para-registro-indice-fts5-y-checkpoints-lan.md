# ADR-005 — SQLite para registro, índice FTS5 y checkpoints LangGraph (3 archivos separados), WAL activado

- **Estado:** aceptada (brief §7)
- **Fecha:** 2026-10-15

## Decisión

**SQLite** para registro, índice FTS5 y checkpoints LangGraph (3 archivos separados), WAL activado. Ruta de migración a Postgres detrás de los puertos.

## Motivo

Cero infraestructura para el MVP; FTS5 trae BM25 nativo.

## Alternativa descartada

Postgres/Elasticsearch desde el día 1.
