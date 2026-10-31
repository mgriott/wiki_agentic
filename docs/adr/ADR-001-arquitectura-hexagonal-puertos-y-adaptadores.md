# ADR-001 — Arquitectura hexagonal (puertos y adaptadores)

- **Estado:** aceptada (brief §7)
- **Fecha:** 2026-10-15

## Decisión

Arquitectura **hexagonal** (puertos y adaptadores).

## Motivo

Docling, LLM, índice y almacenamiento cambiarán; el dominio no debe enterarse. Facilita pruebas sin servicios externos.

## Alternativa descartada

Capas acopladas a FastAPI/SQLite.
