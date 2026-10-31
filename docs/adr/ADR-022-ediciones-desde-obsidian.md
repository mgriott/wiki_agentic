# ADR-022 — Ediciones manuales desde Obsidian (sin *watcher*)

- **Estado:** aceptada
- **Fecha:** 2026-10-19
- **Contexto:** FASE2 · F2-E4. Complementa ADR-021.

## Decisión

1. **Detección por hash, no por eventos del sistema de archivos.** `scan_edits` compara el SHA-256 del cuerpo
   de cada página publicada con `content.sha256`. El worker lo hace cada `WIKI_VAULT_SYNC_INTERVAL_S`
   segundos (5 por defecto; 0 lo desactiva) y al arrancar, y `wiki sync` lo hace a demanda. **No se agrega
   `watchfiles`**: con pocos cientos de páginas, comparar hashes cuesta milisegundos, cubre igual las ediciones
   hechas con el servidor apagado (reconciliación) y no tiene problemas de *debounce* ni de archivos temporales.
   Se revisa si el corpus crece a miles de páginas.
2. **La detección nunca escribe la página.** Encola un trabajo `kind=edit` en la **misma cola secuencial** del
   workspace (ADR-008), con una **copia** del original en `staging/`: el original nunca se mueve ni se reescribe
   (el `quarantine` de una edición rechazada mueve la copia).
3. **Grafo de ingesta con dos entradas:** `START → register` (subida) o `START → load_edit` (edición).
   `load_edit` reemplaza a `register` + `convert` + `normalize` y sigue el camino normal:
   `extract_reference → validate → [review_gate] → commit → chunk → index → publish`. El historial de estados es
   el mismo que el de una subida (`RECEIVED → EXTRACTED → NORMALIZED → …`).
4. **Versión nueva `vN+1`** con `edit: {edited_by: human, previous_version, previous_body_sha256, body_sha256,
   report}` en el *sidecar* y `manual_edit` en `content.normalization`. El diff unificado se guarda en
   `reports/<DOC>/<JOB>.edit.validation.json`.
5. **Fidelidad contra el original.** La edición se valida como cualquier conversión. Agregar o corregir texto
   pasa; borrar mucho o **cambiar una cifra que contradice el original** va a `NEEDS_REVIEW` (verificado en
   pruebas). Mientras tanto el índice, y por lo tanto el chat, sigue sirviendo la versión anterior (ADR-012).
6. **Procedencia:** los `page_starts` se reubican alineando por líneas la versión publicada con la editada
   (`domain/edits.remap_offsets`), así que las citas siguen apuntando a la página correcta del original.
7. **Instantánea de la versión publicada** (`artifacts/<DOC>/v<N>.published.md`) al publicar, y en `wiki vault`
   para los documentos publicados antes de F2-E4 cuyo cuerpo está intacto. Sin instantánea, la edición se
   procesa igual, pero sin diff ni reubicación de páginas (queda anotado).
8. **Nunca se pierde una edición.** Una edición rechazada o en revisión queda en el archivo. El mismo cuerpo
   editado no se vuelve a encolar (`wiki sync` lo informa); editar de nuevo genera un trabajo nuevo.

## Pendiente

- Indexar `notes/` como `type: note` y distinguirlas de las fuentes al citar.
- Renombrar o mover páginas en Obsidian (hoy la ruta es fija: `knowledge/<DOC>.md`).
- Botón de revisión de ediciones en el frontend (hoy el `ReviewPanel` ya lista los `NEEDS_REVIEW`).
