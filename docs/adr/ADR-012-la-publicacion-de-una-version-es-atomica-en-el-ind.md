# ADR-012 — La publicación de una versión es atómica en el índice (una transacción reemplaza los fragmentos de la versión anterior)

- **Estado:** aceptada (brief §7)
- **Fecha:** 2026-10-15

## Decisión

La publicación de una versión es **atómica** en el índice (una transacción reemplaza los fragmentos de la versión anterior).

## Motivo

El chat nunca ve un documento a medio indexar.

## Alternativa descartada

Inserción incremental visible.
