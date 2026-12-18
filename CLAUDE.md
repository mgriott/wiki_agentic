# CLAUDE.md — Wiki Agéntica

Proyecto: wiki de conocimiento basada en Markdown con ingesta gobernada (Docling Serve)
y chat agéntico con citas verificables. Brief completo: docs/BRIEF.md (leerlo antes de cada epic).

## Stack
Python 3.12 · uv · FastAPI · LangGraph (2 grafos: ingesta y chat) · LangChain (init_chat_model)
· SQLite (registro, FTS5/BM25, checkpoints) · Docling Serve vía HTTP · pytest.

## Comandos
- uv sync --all-groups --extra llm-openai --extra llm-anthropic --extra rerank   (sin los --extra se desinstalan)
- uv run pytest
- uv run ruff check . && uv run ruff format --check .
- uv run mypy src
- uv run lint-imports
- uv run wiki doctor | ingest [DIR -r] | jobs | review | search [--format --since] | ask [--debug --full] | reindex | validate-corpus
  (`wiki eval` todavía no existe: F2-E5a)
- uv run uvicorn wiki_agentica.main:app --reload

## Reglas de arquitectura (hexagonal)
- domain/ no importa nada externo.
- application/ usa puertos (Protocols) y langgraph/langchain-core; nunca adaptadores concretos.
- adapters/ implementan puertos. bootstrap/ cablea dependencias. import-linter lo verifica.
- Los nodos de los grafos son funciones delgadas que llaman puertos/casos de uso.

## Reglas del dominio
- Originales intactos con SHA-256. Índices derivados y reconstruibles (reindex).
- No publicar sin validación. Estructural ≠ fidelidad.
- Registrar submitted_at / converted_at en el momento real de la conversión.
- Cada fragmento conserva doc_id, versión, sección, char_start/char_end, página/hoja y hash.
- BM25 es la línea base; vectores/híbrido solo tras evaluación (E8).
- Publicación de una versión = una transacción en el índice.
- Ingesta secuencial (un worker por workspace); el chat corre en paralelo y solo ve publicados.
- interrupt(): sin efectos secundarios antes; el nodo se reejecuta al reanudar.

## Forma de trabajo
- Trabajar epic por epic; empezar en modo plan; una historia por PR.
- No afirmar que una prueba pasó sin ejecutarla; pegar la salida en el PR.
- Justificar cada dependencia nueva. Registrar decisiones nuevas como ADR en docs/adr/.
- Separar hechos confirmados, propuestas y decisiones pendientes.
- Ante una duda de producto listada en docs/BRIEF.md §26, aplicar la recomendación y dejar ADR.
- Código e identificadores en inglés; documentación y mensajes al usuario en español neutro.

## Estado actual (actualizar al cerrar cada epic)
- ✅ E0 fundaciones · ✅ E1 dominio/puertos/fidelidad/política · ✅ E2 Docling (cliente async, procedencia,
  extractores, detector, Docling simulado) · ✅ E3 grafo de ingesta + corpus + CLI · ✅ E4 chunking, FTS5/BM25,
  relaciones, reindex · ✅ E5 API FastAPI + worker secuencial + SSE · ✅ E6 chat agéntico (StateGraph con
  verificación de citas, modo sin LLM, Groq vía init_chat_model) · ✅ E7 frontend React+Vite+TS (frontend/,
  servido por FastAPI desde frontend/dist).
- FASE2 en curso: plan en docs/FASE2.md (orden revisado); ✅ T0 (docs/estado-fase2.md) · T1 (ADR-018:
  ask --debug, volcados en data/traces/, sondeo real del LLM en doctor, respaldo sin LLM; docs/diagnostico-T1.md).
  ✅ F2-E5a `wiki eval` (búsqueda: Recall@8 0.80, MRR 0.81; eval/runs/). ✅ F2-E6a: section_id en resultados +
  herramienta read_passage (q01–q04: 4/4 correctas, −55–80 % tokens). F2-E1: auditoría/contrato/ADR-019/020 en
  propuesta, esperan aprobación del usuario antes de F2-E2. Pendiente: q05–q11 tras la cuota diaria de Groq.
  ✅ F2-E7 (eval/runs/F2-E7-informe.md): dataset base-v1 (43 preg.); Snowball por defecto (ADR-023, R@8 .875→.931);
  pesos BM25 y tamaño de fragmento sin cambio (3000 prometedor: decidir con evaluación de respuestas).
  ✅ F2-E5b código: `wiki eval --answers [--only q01,q02] [--no-judge]` (A/B/C/D/E automático, juez LLM opcional);
  falta correrlo con un LLM disponible. ✅ Panel de depuración en el frontend (casilla "Depuración" del chat, P9).
  ✅ F2-E9 servidor MCP de solo lectura: `wiki mcp [--transport http]` (ADR-024, docs/runbooks/mcp.md).
  ✅ F2-E3 bóveda Obsidian: `wiki vault` (ADR-021, docs/runbooks/obsidian.md). Páginas con front matter + bloques
  wiki:*; hash/chunking/fidelidad SIEMPRE sobre el cuerpo (CorpusStore.read_body/body_sha256). Layout sin mover.
  ✅ F2-E4 ediciones desde Obsidian (ADR-022): `wiki sync` + worker cada 5 s; trabajo kind=edit → load_edit →
  validación contra el original → vN+1; page_starts reubicados; instantánea artifacts/<DOC>/v<N>.published.md.
  ✅ F2-E2 telemetría (ADR-019/020 aprobadas): data/db/telemetry.sqlite, `wiki trace [RUN|THR|JOB|req]`, GET /runs;
  texto solo con WIKI_TRACE_CONTENT=local; hilos de chat >30 días se podan al arrancar.
  ✅ F2-E6 paso 1 (ADR-025): búsqueda previa por defecto (WIKI_AGENT_PREFETCH) → modelo local 1/11 → 9/11.
  LLM local: qwen3-4b-8k = qwen3:4b-instruct-2507 + num_ctx 8192 (docs/runbooks/qwen3-4b-8k.Modelfile).
  ✅ Mejoras de la guía (guia_wiki_agentica_claude.md, 2026-10-27):
  - `wiki ingest <carpeta> -r --include/--exclude`: omite por SHA-256 antes de copiar (publicado, en curso o en
    cuarentena) y no se detiene ante un error.
  - MD/TXT se convierten sin Docling (ADR-026, WIKI_NATIVE_FORMATS). TXT está habilitado.
  - Duplicados de trabajos en curso o en revisión. Reintentos manuales limitados (WIKI_MAX_MANUAL_RETRIES).
  - validate-corpus no se cae con un YAML roto y verifica ubicación, formatos y originales duplicados.
  - access.classification (ADR-027): se registra y se filtra. Cómo aplicarla en el chat está PENDIENTE de
    aprobación.
  - Filtros de búsqueda (formato, clasificación, fecha) en la CLI, MCP y la herramienta del agente.
    original_name en cada resultado.
  - [[wikilinks]] como enlaces explícitos. reindex recalcula todas las relaciones (--relations-only).
  - Migraciones: registry v3 e index v2. Correr `wiki reindex` en data/ para poblar clasificación y archivo
    original.
  ✅ F2-E10 rerank (ADR-028):
  - RerankingSearchIndex: cross-encoder mMiniLM ONNX que reordena los 10 primeros de BM25 (256 tokens). Va en
    el camino de consulta; la ingesta y las relaciones usan el índice sin rerank.
  - Resultado: MRR .779→.852, R@3 .838→.932, p95 0,85 s.
  - Extra `rerank` (uv sync … --extra rerank). WIKI_RERANK=onnx; el valor por defecto en el código es none.
  ✅ ADR-029: dataset eval/datasets/temas-v1.yaml ("¿qué es X?", con X = tema del documento). Si BM25 empata,
  se repite puntuando solo el contenido. temas-v1: MRR .28→.35; base-v1 sin cambios.
  ✅ ADR-030 fichas generadas:
  - Pasajes y documento, con citas validadas. Nunca se citan.
  - Artefacto v<N>.summaries.json, con avance guardado pasaje por pasaje.
  - `wiki summarize`, el worker cuando está ocioso y `wiki eval --delivery`.
  - El chat recibe un paquete de orientación (ficha del documento + ficha del pasaje + 2 lecturas):
    temas-v1 entregado 17 %→67 %; base-v1 igual.
  - Solo LLM local (decisión del usuario), con qwen3-4b-8k.
  - Hecho: El Quinto Sello. Pendientes: El Rapto y el Informe anual.
  - AVISAR AL USUARIO antes de cargar cualquier modelo en Ollama y al terminar.
  - Pendiente: eval --answers con y sin rerank. Siguen los pasos 2 (dataset con preguntas entre documentos) y
    3 (chat v2 orquestador/workers).
  ✅ F2-E8 búsqueda híbrida (ADR-031, 2026-12-02): semántica por ventanas de 600 car. (e5-small ONNX, tabla
  chunk_vectors, mejor ventana por fragmento) + BM25 con RRF, por debajo del rerank. ACTIVA en .env
  (`WIKI_SEARCH_MODE=hybrid`; por defecto del código `bm25`; tras cambiar modelo/ventana: `wiki reindex`).
  vs BM25+rerank: temas-v1 R@8 .36→.56, parafrasis-v1 (nuevo, 19 preg.) R@8 .74→.84, base-v1 R@8 igual (.987),
  entrega base-v1 .865→.838 (pierde q44). Latencia p95 +0,4 s. El vector del fragmento entero NO servía.
  Sesgo: la ventana se eligió con parafrasis-v1. Pendiente: datasets más grandes y cross_doc.
  ✅ ADR-032 cobertura por documento nombrado (2026-12-02): si la consulta nombra ≥2 documentos (título, archivo
  o primera línea; `domain/mentions.py`), `QueryService.search_knowledge` pone primero el mejor resultado de cada
  uno (solo añade). Entrega base-v1 .838→.865 (cross_doc 0→1, es 1 pregunta); temas/paráfrasis iguales. Dataset
  nuevo `entre-docs-v1` (5 preg., neutral: dentro del documento la evidencia queda en puestos 3–12) y plantilla
  `eval/datasets/propias-v1.yaml` para las preguntas del usuario (única medida sin sesgo). numeric_table q03 y
  q07/q18/q27/q44 son casi aciertos (puestos 3–8): 4 políticas de lectura probadas, ninguna justifica su costo.
  ✅ ADR-033 (clasificación en el chat): con proveedor en la nube (groq/anthropic/openai/azure_openai) los
  documentos confidential/restricted son invisibles para el chat y las fichas (`QueryService.withheld`); con
  Ollama o sin LLM no cambia nada. Dataset `propias-v1` (21 preg., escritas por Claude por encargo; no son
  independientes). ADR-034: reformulación de consultas con LLM descartada (72→67/86), chat v2 aplazado.
  ADR-032 ampliado: alcance con 1 documento nombrado («en futuro hogar»), nombres cortos, títulos repetidos
  limpios solo al mostrar/nombrar (el índice conserva el original), guarda contra primeras líneas que son
  oraciones. A/B respuestas (servidor, gemma4:26b): híbrido 15/19 vs BM25 12/19 en parafrasis-v1, 4/6 vs 2/6 en
  temas-v1. Fichas de los 4 docs hechas. 508 pytest OK, ruff/mypy/lint-imports limpios.
  ✅ 2026-12-08/09 revisión del índice (ADR-035/036): BD vectorial NO hace falta (fuerza bruta 8 ms; reabrir con
  >50 000 vectores o >150 ms; primero `sqlite-vec`). Medidos y RECHAZADOS (código apagado por defecto): rerank sobre
  ventana enfocada `WIKI_RERANK_WINDOW_CHARS` (H1), embedder nomic vía Ollama (`WIKI_EMBED_PROVIDER=ollama`) y contexto
  «título > sección» en los vectores `WIKI_EMBED_CONTEXT` (H2: temas-v1 R@8 .556→.417). Hechos: H3 (timeout de Docling
  no se reenvía) y H4 (`wiki doctor` avisa vectores faltantes). Pendiente solo si se quiere mejorar temas-v1: variante
  de H1 o `bge-m3` (pedir permiso antes de descargar al servidor); medir con preguntas del usuario (propias-v1).
- LLM: el .env apunta a un SERVIDOR DE MODELOS REMOTO por Tailscale (`WIKI_LLM_BASE_URL`, hoy gemma4:26b).
  REGLA DEL USUARIO (2026-12-02): NUNCA usar el Ollama de este equipo (hay un `ollama serve` local: no tocarlo);
  `wiki doctor` ya no mide la memoria local cuando el servidor es remoto. Fichas: `WIKI_SUMMARY_MODEL=gemma4:26b`
  (~25 s por pasaje). Groq (openai/gpt-oss-120b) sigue disponible. Pendiente: E6.5 spike create_agent (opcional).
  ✅ ADR-037 (2026-12-18) Claude como proveedor alternativo: `WIKI_LLM_PROVIDER=anthropic|ollama`,
  `WIKI_CLAUDE_MODEL` (vacío = claude-sonnet-5-5), `ANTHROPIC_API_KEY` solo en el .env real/entorno. Sin
  `temperature`; `thinking=between_tools`. No se admite con WIKI_ENVIRONMENT=production. Variables vacías = ausentes.
  Interruptor: `scripts/cambiar-modelo.sh estado|claude|ollama`; desarrollo: `scripts/dev.sh claude|ollama`
  (clave en ~/.config/wiki-agentica/claude.env, chmod 600). PENDIENTE: cargar la clave y probar en real
  (`wiki doctor`, `wiki ask`); fichas siguen siendo solo del modelo local.
  ✅ Proyectos (2026-12-18, ADR-038/039/040): pestañas «Proyectos» y «Políticas». Proyecto = nombre + tema + contexto +
  documentos ELEGIDOS (el chat solo ve esos: `QueryService.allowed`). Hilos guardados (`thread_turns`, con citas) en
  data/db/projects.sqlite (SQLite, no Postgres); los hilos de proyectos no se podan. Memoria = notas del proyecto
  (orientan, no se citan); mem0 evaluado y DESCARTADO (ADR-039). Políticas: reglas fijas (`FIXED_RULES`) + globales +
  del proyecto; guardarraíl `strict_citations` (por defecto ENCENDIDO): sin citas válidas tras la reparación →
  «EVIDENCIA INSUFICIENTE» + fragmentos. API: /workspaces/{ws}/projects…, /policies, /settings/guardrails.
  El chat sin proyecto (CLI/MCP/eval/pestaña Chat) no cambia. PENDIENTE: probarlo con el LLM real y con el usuario.
- Frontend: cd frontend && npm ci && npm run build | npm run dev (proxy a :8000) | npm test.
- Aceptación real hecha: Rapture.pdf → PUBLISHED (hash conservado, 45 págs, 73 fragmentos, fidelidad 0.999/1.0,
  páginas citadas verificadas contra pdftotext).
- Decisiones: docs/adr/ADR-013..040 (Q1: Groq; Q3: React+Vite+TS; procedencia por marcadores de página).
- Pruebas reales contra Docling: `LIVE_RAPTURE_PDF=... uv run pytest -m docling_live`.
- 2026-10-31: spike BM25+trigram/LIKE descartado (sin mejora). .env: WIKI_AGENT_PREFETCH_READ=2 y
  WIKI_RERANK_CANDIDATES=20 → evidencia entregada base-v1 86,5 %, temas-v1 83,3 % (eval/runs/20261031T0838*).
  Pendiente de cierre: cross_doc (0 %), numeric_table (50 %), fichas de El Rapto/Informe anual, eval --answers.
- Commits solo cuando el usuario lo pida (primer commit: 2026-10-31).
