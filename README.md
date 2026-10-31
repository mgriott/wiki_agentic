# Wiki Agéntica

Wiki de conocimiento basada en Markdown con **ingesta gobernada** (Docling Serve → Markdown canónico
validado, segmentado e indexado con BM25) y **chat agéntico** que responde con citas verificables.
Dos grafos LangGraph sobre una arquitectura hexagonal (FastAPI, SQLite, uv).

- Brief completo: [`docs/BRIEF.md`](docs/BRIEF.md) · Decisiones: [`docs/adr/`](docs/adr/README.md)
- Guía para Claude Code: [`CLAUDE.md`](CLAUDE.md)

## Inicio rápido

```bash
uv sync --all-groups
cp .env.example .env
uv run wiki doctor          # verifica FTS5, poppler, Docling Serve, LLM y data/
uv run pytest
uv run uvicorn wiki_agentica.main:app --reload   # GET /health
```

## Ingesta de muchos archivos

```bash
uv run wiki ingest docs_empresa/ --recursive               # carpetas: omite ocultos y temporales
uv run wiki ingest docs_empresa/ -r --include '*.pdf' --exclude '*/borradores/*'
uv run wiki ingest plan.pdf --classification confidential  # public | internal | confidential | restricted
```

- Antes de copiar cada archivo se calcula su SHA-256: lo ya publicado, en curso o en cuarentena se omite
  (`--retry-quarantined` para reprocesar la cuarentena). Volver a pasar una carpeta grande solo cuesta el hash.
- Markdown y TXT se convierten sin Docling (ADR-026); el resto pasa por Docling Serve.
- Un archivo con error no detiene el lote (`--fail-fast` para detenerse); al final se muestra un resumen.

## Búsqueda, validación y relaciones

```bash
uv run wiki search "costes logísticos" --format pdf --since 2026-01-01 --classification internal
uv run wiki validate-corpus     # YAML ilegibles, esquema, ubicación, hashes y originales duplicados
uv run wiki reindex             # reconstruye el índice y recalcula relaciones ([[wikilinks]] incluidos)
uv run wiki reindex --relations-only
```

## Rerank (ADR-028)

```bash
uv sync --all-groups --extra llm-openai --extra rerank
WIKI_RERANK=onnx uv run wiki doctor      # descarga (~120 MB) y verifica el cross-encoder
WIKI_RERANK=onnx uv run wiki eval --name con-rerank
```

BM25 propone candidatos y un cross-encoder multilingüe (ONNX, CPU) reordena los 10 primeros. Medido en
base-v1: MRR 0,779 → 0,852 y R@3 0,838 → 0,932, con unos 0,7 s más por búsqueda.
