# ADR-021 — Bóveda Obsidian: metadatos híbridos y páginas envueltas (modifica ADR-007)

- **Estado:** aceptada
- **Fecha:** 2026-10-19
- **Contexto:** FASE2 · F2-E3. Respuestas por defecto de P1–P4 aplicadas.

## Decisión

1. **Una bóveda por workspace:** `data/workspaces/<ws>/` se abre en Obsidian (P3).
2. **Página envuelta** (`domain/vault.py`): `knowledge/<DOC>.md` = *front matter* + bloque
   `<!-- wiki:header:* -->` (enlace al original, versión, verificación) + **cuerpo canónico** + bloque
   `<!-- wiki:related:* -->` (relacionados). Invariante probado: `split_page(compose_page(...)).body == body`
   byte a byte.
3. **El cuerpo es lo único canónico.** `content.sha256`, la fidelidad, el chunking y `char_start/char_end` se
   calculan sobre el cuerpo (`CorpusStore.read_body` / `body_sha256`). Por eso la migración **no reindexa ni
   reconvierte nada**: se verificó con el corpus real (validación OK, búsqueda idéntica, misma evaluación).
4. **Metadatos híbridos** (modifica ADR-007, que pedía Markdown sin *front matter*):
   - el YAML *sidecar* sigue siendo la fuente de verdad del sistema;
   - claves del sistema en el *front matter* (`id`, `title`, `type`, `source`, `format`, `version`,
     `verification`, `published`): se regeneran; si se editaron a mano, se restauran y se avisa;
   - cualquier otra clave es del usuario (`tags`, `aliases`, `notes`…): se conserva y se copia al *sidecar*
     bajo `user:`. Lectura tolerante con YAML (Obsidian reordena y reformatea).
5. **Una edición manual del cuerpo nunca se pisa:** si su hash no coincide con `content.sha256`, la página no
   se reescribe y `validate-corpus` lo informa. Procesar la edición como versión nueva es F2-E4.
6. **Enlaces Markdown estándar relativos** (P2); los destinos con espacios van entre `<…>`. La similitud léxica
   se muestra en ambos sentidos. `index.md` es el MOC: documentos por formato y fecha, enlace al original, notas
   humanas (`notes/`) y enlaces rotos de las notas.
7. **Cuándo se regenera:** al publicar (si falla, la publicación sigue siendo válida y se registra un evento)
   y con `wiki vault` (migración y reparación; idempotente).

## Desvío respecto de FASE2 (pendiente de confirmar)

FASE2 propone mover a `docs/`, `_system/` (metadata, artifacts, reports, staging, quarantine) y `sources/`.
**No se movió nada:** `knowledge/` cumple la función de `docs/`, y mover exige reescribir todas las rutas de
los *sidecars*, con riesgo y sin ganancia funcional. Obsidian, por defecto, no muestra los `.yaml` ni los
`.json`, así que solo se ven carpetas de sistema (`metadata/`, `artifacts/`…) en el explorador. Si molesta,
la migración a `_system/` se puede hacer después con un *script* y `validate-corpus` + `reindex`.

## Pendiente

- Indexar `notes/` como `type: note` y procesar ediciones del cuerpo: F2-E4.
- Avisar sobre `[[wikilinks]]` en las notas (hoy no se analizan).
- Enlace `obsidian://open?vault=<ws>&file=knowledge/<DOC>.md` en las citas del chat (opcional).
