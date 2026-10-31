# Estado de partida de FASE2 (T0) — 2026-10-19

Verificación hecha por Claude Code contra el repo y el entorno local. Se separa lo **verificado** (✅,
con la salida real), lo **roto** (❌) y lo **no probado** (❓).

## ✅ Verificado

### Calidad del código (después de los arreglos de T1)

```text
$ uv run pytest -q
295 passed, 2 skipped in 7.17s        # los 2 omitidos requieren LIVE_RAPTURE_PDF
$ uv run ruff check . && uv run ruff format --check .
All checks passed!
169 files already formatted
$ uv run mypy src
Success: no issues found in 98 source files
$ uv run lint-imports
Contracts: 4 kept, 0 broken.
$ cd frontend && npm test
 Test Files  2 passed (2)
      Tests  6 passed (6)
```

### Servicios

`uvicorn wiki_agentica.main:app` arranca; `GET /` sirve el frontend (`200`) y `GET /health` devuelve:

```text
data_dir ok · sqlite_fts5 ok (SQLite 3.53.1 con FTS5 y bm25()) · poppler ok (26.01.0)
docling_serve ok (docling-serve 1.37.0, docling 2.138.0)
llm warn: ollama:qwen3:8b · WIKI_LLM_NUM_CTX no declarado … ; no cabe en memoria: necesita ≈5.6 GB
          y hay 5.2 GB libres; el kernel matará a Ollama (OOM)
workers.default: running, queue 0
```

### Corpus publicado (`default`)

| Documento | Formato | Fragmentos | Secciones | Observación |
|---|---|---|---|---|
| DOC-000001 *El Rapto* | PDF | 73 | 5 | La sección `s0001` tiene **55 fragmentos / 81 900 caracteres** |
| DOC-000002 *Informe anual* | DOCX | 2 | 2 | Documento de prueba |
| DOC-000003 *El Quinto Sello* | PDF | 104 | 6 | Las secciones `s0003` (64 943 car.) y `s0002` (54 070 car.) son enormes |

Los sermones casi no tienen encabezados: en DOC-000001, las primeras 510 líneas no tienen ninguno.
Por eso `get_section` devuelve secciones de 50 000–80 000 caracteres, que `max_tool_chars=6000` recorta
a unos pocos fragmentos (fallo **D**; ver `docs/diagnostico-T1.md`).

### LLM

- `.env`: `WIKI_LLM_PROVIDER=ollama`, `WIKI_LLM_MODEL=qwen3:8b`, `WIKI_LLM_BASE_URL=http://127.0.0.1:11434/v1`.
  También tiene `GROQ_API_KEY`.
- ❌ **Ollama con `qwen3:8b` no funciona en este equipo.** El `Connection error` del chat es un OOM-kill.
  Salida de `journalctl -u ollama`:
  ```text
  llama_context: n_ctx = 4096
  llama_context: n_ctx_seq (4096) < n_ctx_train (40960) -- the full capacity of the model will not be utilized
  systemd[1]: ollama.service: The kernel OOM killer killed some processes in this unit.
  systemd[1]: ollama.service: Failed with result 'oom-kill'.
  ```
  Equipo: 15 GB de RAM, ≈5 GB disponibles, 12 CPU, sin GPU NVIDIA. Modelo: 5,2 GB en disco.
  Aunque cupiera, correría con ventana de 4096 tokens y en CPU.
- ✅ **Groq** responde: `GET /models` con la clave del `.env` lista `openai/gpt-oss-120b` (el modelo de ADR-016).

## ❌ Roto o inconsistente

- Ollama + `qwen3:8b`: OOM (arriba). Opciones: liberar memoria, un modelo más chico (`qwen3:4b`) o Groq.
- `CLAUDE.md` lista `wiki eval`, pero el comando **no existe** y `eval/` estaba vacío (E8 nunca se empezó).
- Ollama + `qwen3:8b` fue elegido a propósito hoy y llegó a responder (≈1,6 min por pregunta en CPU). El OOM
  depende de la memoria libre del momento (Chrome, docling-serve ≈0,9 GB): es **intermitente**, no permanente.

## ❓ No probado

- **Obsidian:** abrir `data/workspaces/default/` como bóveda. Requiere la aplicación de escritorio; queda para ti.
  Se sabe por el código que las conversiones están en `knowledge/` sin *front matter*, los YAML en
  `metadata/` y los originales en `sources/`.
- Ingesta nueva de un DOCX o XLSX real con el frontend (está cubierta por pruebas e2e con Docling simulado).
- Si Ollama acepta `num_ctx` por la API `/v1` mediante `extra_body` (no se probó para no provocar otro OOM).

## Arreglos de T1 aplicados (ADR-018)

| Arreglo | Dónde |
|---|---|
| `doctor` y `/health` sondean el LLM: Groq/OpenAI (`/models`), Ollama (modelo descargado, ventana, memoria) | `adapters/outbound/llm/diagnostics.py` |
| Si el LLM falla, el chat responde en modo sin LLM, con citas y una advertencia clara | `application/chat/nodes.py`, `graph.py` |
| Volcados de depuración en `data/traces/*.jsonl` con retención (`WIKI_TRACE_RETENTION_DAYS`, 7) | puerto `TraceSink`, `adapters/outbound/traces/jsonl.py` |
| Configuración visible en cada ejecución depurada (`debug_run_config`), tokens estimados y aviso de ventana | `nodes.py`, CLI `ask --debug` |
| `WIKI_LLM_NUM_CTX` declara la ventana real para verificarla | `bootstrap/settings.py` |

## Actualización 2026-10-19 (tarde): modelo local liviano

- El usuario creó `qwen3-4b-8k` (Modelfile `FROM qwen3:4b` + `PARAMETER num_ctx 8192`): 3,9 GB cargado, ventana
  8192 confirmada por `ollama ps` y `doctor`.
- ❌ **`qwen3:4b` es hoy Qwen3-4B-2507 *thinking*** (ventana nativa de 262 144 tokens; `/api/show` →
  `thinking.values == [true]`): **el razonamiento no se puede desactivar**. Con `reasoning_effort: "none"` el
  modelo razona igual y el texto se filtra en `content` sin etiquetas. Medido: una llamada del agente llegó a
  más de 2000 tokens generados a 2,4–6,5 tokens/s, y la evaluación de respuestas no completó ni una pregunta en
  18 minutos.
- Con ClickHouse y MinIO en marcha, la carga llegó a 240 con la swap llena: con ~1 GB libre, el modelo local
  compite por memoria.
- Arreglos: `doctor` avisa cuando el modelo razona siempre, y `WIKI_LLM_MAX_TOKENS` (1024 por defecto) acota
  cada respuesta.
- **Pendiente del usuario:** recrear `qwen3-4b-8k` desde `qwen3:4b-instruct-2507-q4_K_M` (sin razonamiento, con
  herramientas). Después: `uv run wiki eval eval/datasets/t1-semilla.yaml --answers`.
