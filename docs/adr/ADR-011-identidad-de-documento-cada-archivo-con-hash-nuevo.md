# ADR-011 — Identidad de documento: cada archivo con hash nuevo es un documento nuevo; una nueva versión solo se declara explícitamente (replaces_doc_id)

- **Estado:** aceptada (brief §7)
- **Fecha:** 2026-10-15

## Decisión

Identidad de documento: **cada archivo con hash nuevo es un documento nuevo**; una nueva versión solo se declara explícitamente (`replaces_doc_id`). Mismo hash en el workspace → `DUPLICATE`.

## Motivo

"No importa el nombre": dos `informe.pdf` distintos no deben pisarse.

## Alternativa descartada

Versionar por nombre de archivo.
