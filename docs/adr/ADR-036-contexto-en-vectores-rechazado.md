# ADR-036 — Contexto «título > sección» en los vectores: rechazado, código apagado

- **Estado:** aceptada (como rechazo). `WIKI_EMBED_CONTEXT` queda en `false` por defecto.
- **Fecha:** 2026-12-08
- **Contexto:** BM25 tiene título y encabezados como columnas, pero el vector de cada ventana (ADR-031) solo
  veía su texto. Hipótesis (H2 del plan de ADR-035): anteponer «título > sección» a la ventana antes de
  vectorizarla ayudaría sobre todo a las preguntas «¿qué es X?» (temas-v1, la métrica más débil).

## Qué se implementó
`domain/windows.py::window_context/with_context`, parámetro `embed_context` de `Fts5SearchIndex`, ajuste
`WIKI_EMBED_CONTEXT`. La etiqueta de vectores pasa a `…|w600|ctx`, así que los vectores viejos dejan de contar y
`wiki reindex` los recalcula. El fragmento citado y su snippet no cambian (el contexto solo entra al vector).

## Resultado (5 datasets, `wiki eval`, reindexado con contexto; H0 = línea base del mismo día)
| Dataset | MRR H0 → H2 | R@3 H0 → H2 | R@8 H0 → H2 |
|---|---|---|---|
| base-v1 | .846 → .840 | .865 → .865 | .987 → .973 |
| temas-v1 | .485 → .443 | .306 → .361 | .556 → **.417** |
| parafrasis-v1 | .771 → .692 | .789 → .737 | .842 → .789 |
| propias-v1 | .809 → .807 | .905 → .857 | .905 → .857 |
| entre-docs-v1 | .445 → .435 | .200 → .200 | .300 → .200 |

## Decisión
**Rechazada.** El criterio fijado antes de medir exigía que temas-v1 R@8 no bajara: bajó de .556 a .417, y
ningún otro dataset mejoró. La única subida (temas-v1 R@3) no compensa. Probable causa: con ventanas de 600
caracteres el prefijo repetido en todas las ventanas de un documento las acerca entre sí y resta
discriminación entre fragmentos del mismo documento. El código queda apagado por defecto (no se borra: es
pequeño, probado y deja la opción de reintentarlo con otro modelo).

## Siguiente (solo si se quiere mejorar temas-v1)
Variante de H1 (título + ~300 caracteres iniciales + mejor ventana para el cross-encoder) o un embedder
multilingüe mayor (`bge-m3`), pidiendo permiso antes de descargar modelos al servidor. Antes, medir con
preguntas del usuario (`propias-v1.yaml`): los datasets actuales los escribió Claude.
