# Runbook — Usar la wiki como bóveda de Obsidian

## Abrir

Obsidian → *Open folder as vault* → `data/workspaces/default/`. Empieza por `index.md`.

## Ajustes recomendados (Settings → Files & links)

| Ajuste | Valor | Por qué |
|---|---|---|
| Use [[Wikilinks]] | **off** | La wiki usa enlaces Markdown estándar (ADR-021) |
| New link format | **Relative path to file** | Los enlaces siguen funcionando fuera de Obsidian |
| Default location for new notes | **In the folder specified below → `notes`** | Las notas humanas viven en `notes/` |

## Qué se puede editar

| Dónde | ¿Editar? | Qué pasa |
|---|---|---|
| Propiedades del usuario (`tags`, `aliases`, `notes`, otras) | Sí | Se conservan y se copian al YAML (`user:`) |
| Propiedades del sistema (`id`, `title`, `source`…) | No | Se restauran en la próxima regeneración, con aviso |
| Bloques `<!-- wiki:… -->` | No | Se regeneran |
| Cuerpo del documento | Sí (F2-E4) | Se publica como versión nueva en segundos (servidor) o con `wiki sync`. Si contradice al original (p. ej. otra cifra) o borra mucho, pasa a revisión y el chat sigue con la versión anterior |
| `notes/*.md` | Sí | Aparecen en `index.md`; sus enlaces rotos se listan |
| `sources/`, `metadata/`, `artifacts/` | No | Son del sistema |

## Regenerar y sincronizar

```bash
uv run wiki vault             # propiedades, bloques e index.md (idempotente)
uv run wiki sync              # publica las ediciones del cuerpo (el servidor lo hace solo cada 5 s)
uv run wiki jobs              # estado de las ediciones (NEEDS_REVIEW → wiki review JOB --approve)
uv run wiki validate-corpus   # 0 errores cuando no hay ediciones pendientes
```

## Si algo sale mal

- `⏭️ … no se sobrescribe`: el cuerpo de esa página tiene una edición sin publicar. Corre `wiki sync`.
- `⏸️ … ya tiene un trabajo`: esa misma edición está en revisión o fue rechazada. Revísala con `wiki jobs`
  o vuelve a editar la página.
- Copia de seguridad previa a la migración del 2026-10-19: ver la salida de la sesión de Claude Code.
