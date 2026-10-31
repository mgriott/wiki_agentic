# ADR-004 — Docling Serve vía HTTP (adaptador), no la librería docling embebida

- **Estado:** aceptada (brief §7)
- **Fecha:** 2026-10-15

## Decisión

**Docling Serve vía HTTP** (adaptador), no la librería `docling` embebida.

## Motivo

Ya está desplegado; aísla dependencias pesadas (modelos, torch) del servicio Python.

## Alternativa descartada

`langchain-docling` / `docling` en proceso.
