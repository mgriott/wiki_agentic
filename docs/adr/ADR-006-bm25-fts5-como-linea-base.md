# ADR-006 — BM25 (FTS5) como línea base

- **Estado:** aceptada (brief §7)
- **Fecha:** 2026-10-15

## Decisión

**BM25 (FTS5) como línea base.** Vectores/híbrido/rerank como adaptadores alternativos del mismo `SearchIndexPort`, activables por configuración tras evaluación.

## Motivo

Principio 6; evidencia de Agentic-R sobre utilidad ≠ similitud.

## Alternativa descartada

Vector store desde el inicio.

**Seguimiento:** los vectores/híbrido se implementaron y midieron en [ADR-031](ADR-031-busqueda-hibrida-semantica.md).
