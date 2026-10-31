# Wiki Agéntica — Fase 2: observabilidad, Obsidian, evaluación y chat (tareas para Claude Code)

> Complementa `docs/BRIEF.md`.
> **Estado de partida:** el `CLAUDE.md` del repo marca E0–E7 como completados y E8 (evaluación) como pendiente. Es el estado documentado, no una verificación independiente; la tarea T0 lo confirma.
>
> **Revisión 2026-10-19 (Claude Code), contrastada con el repo.** Correcciones aplicadas en este documento:
> - **Numeración de ADR.** ADR-013 a ADR-017 ya existían. Las ADR nuevas de esta fase empiezan en la **ADR-018** (ver la tabla de ADR al final).
> - **Tokenizador.** El índice usa `unicode61 remove_diacritics 2`, **sin stemming**: no es porter.
> - **`num_ctx` en Ollama.** El adaptador usa la API compatible con OpenAI (`/v1`), que no acepta `num_ctx` por petición. Se fija en el servidor (`OLLAMA_CONTEXT_LENGTH`) o en un Modelfile, y se declara en `WIKI_LLM_NUM_CTX` para verificarlo.
> - **Rutas.** Las conversiones viven hoy en `knowledge/<DOC>.md`, sin *front matter*.
> - **Evaluación.** `eval/` estaba vacío y `wiki eval` no existe, aunque `CLAUDE.md` lo lista.
> - **Orden.** La evaluación de búsqueda pasa antes que Obsidian (ver §1).

---

## 0. Principios de esta fase

1. **Contrato antes que tecnología.** Esta fase no consiste en instalar herramientas. Define tres contratos:
   - el contrato de **eventos de observabilidad**;
   - el contrato **corpus Markdown ↔ Obsidian ↔ índice**;
   - el contrato de **evaluación**.
2. **Auditar antes de agregar.** Se reutiliza lo que ya existe: `structlog`, eventos del registro, SSE y `wiki doctor`. Cada dependencia nueva (Prometheus, OpenTelemetry, Grafana, LangSmith, `watchfiles`…) entra con una ADR y evidencia de que aporta.
3. **Medir antes de mejorar.** Ningún cambio en el chat o en el ranking sin línea base y comparación.
4. **Las iniciativas no se mezclan.** La observabilidad no cambia la lógica funcional. Las mejoras funcionales (chat, BM25) van en epics propios.
5. Rigen los principios del brief: trazabilidad, no inventar resultados y pegar la salida real de las pruebas.

## 1. Orden de trabajo

| # | Epic | Por qué en este orden |
|---|---|---|
| **T0** | Verificación del estado real | No construir sobre supuestos. |
| **T1** | Diagnóstico inmediato con `wiki ask --debug` | Separar el fallo de búsqueda, de recorte de contexto y del modelo en las preguntas que hoy fallan. |
| **F2-E5a** | Evaluación de búsqueda: dataset + `wiki eval` (Recall@K, MRR, nDCG) | Deterministas, no necesitan trazas. Línea base **antes** de tocar el chat o el ranking. |
| **F2-E1 + E2** | Observabilidad liviana: contrato de eventos (absorbe `debug_*`), almacén local, `wiki trace`, panel de depuración | Las trazas permiten el clasificador A/B/C/D automático. |
| **F2-E5b** | Evaluación de respuestas y clasificador A/B/C/D por modelo | La distribución decide si va primero F2-E6 o F2-E7. |
| **F2-E6a** | Arreglo del fallo D (presupuesto por tokens, fragmentos completos) | Cambio chico en `budget.py`; ver el diagnóstico de T1. |
| **F2-E7** | Ajuste de BM25 y de consultas | Ataca el fallo A, medido contra la línea base. |
| **F2-E6** | Chat agéntico v2 | Ataca los fallos B y C. |
| **F2-E3** | Contrato de la bóveda Obsidian | Define dónde vive cada cosa y qué es la fuente de verdad. |
| **F2-E4** | Sincronización de ediciones | El epic más caro; se adelanta solo si P1 lo pide. |
| **F2-E8** | Observabilidad: métricas y paneles (condicionado) | Prometheus y Grafana solo si la ADR-020 lo justifica. |
| **F2-E9** | Servidor MCP | Interfaz para agentes externos sobre las mismas herramientas. |
| **F2-E10** | Búsqueda híbrida experimental | Solo si la evaluación muestra consultas semánticas que BM25 no resuelve. |

> **Avance al 2026-10-19:** ✅ T0 · ✅ T1 · ✅ F2-E1 (aprobado) · ✅ F2-E5a · ✅ F2-E5b (código, falta correr con LLM) · ✅ F2-E6a · ✅ F2-E7 · ✅ panel de depuración (P9) · ✅ F2-E9 (MCP) · ✅ F2-E3 (Obsidian, sin mover carpetas: ADR-021) · ✅ F2-E4 (ediciones, sin watcher: ADR-022). ✅ F2-E2 (telemetría local). Pendientes: F2-E6; condicionados: F2-E8, F2-E10.

> Orden revisado el 2026-10-19: la evaluación de búsqueda y el arreglo del fallo D van antes que Obsidian, porque el reclamo actual es la calidad del chat.

Taxonomía de fallos del chat, usada en toda la fase:

| Fallo | Síntoma | Dónde se ataca |
|---|---|---|
| **A. Recuperación insuficiente** | La respuesta omite información que sí existe en la wiki. | F2-E7 (BM25, consultas, metadatos, relaciones) |
| **B. Parada prematura** | Encuentra un fragmento y responde sin revisar otras secciones o documentos. | F2-E6 (iteración, evaluación de cobertura) |
| **C. Mala síntesis** | Tiene buena evidencia, pero la respuesta omite puntos, es confusa o no contesta todas las partes. | F2-E6 (síntesis por puntos, verificación de cobertura), elección de modelo |
| **D. Contexto recortado** | La búsqueda trajo el dato, pero el modelo nunca lo vio: lo cortó `max_tool_chars` (6000), `compact_turn` (más de 14000 caracteres por turno) o la ventana del modelo (`num_ctx` en Ollama). | F2-E6 (presupuesto de contexto por tokens, síntesis desde el almacén de evidencia) |
| **E. Falla del proveedor** | El modelo nunca llega a responder: salida no interpretable (`tool_use_failed`), cuota, caída u OOM. Desde ADR-018 el chat responde en modo sin LLM. | Elección de proveedor y modelo, reintento con un modelo alternativo |

> Categoría **E** agregada tras T1 (`docs/diagnostico-T1.md`): Groq `gpt-oss-120b` falló en 2 de 11 preguntas.

> El fallo **D** salió de usar `--debug` con datos reales. Sin instrumentación se confunde con B o C y culpa al LLM sin motivo.

---

## T0 — Verificación del estado real

- Ejecutar `uv run pytest`, `ruff`, `mypy` y `lint-imports`, y pegar la salida real.
- Levantar la API y el frontend, ingerir `Rapture.pdf` y un DOCX o XLSX, hacer preguntas en el chat y anotar qué funciona y qué no.
- Abrir `data/workspaces/default/` como bóveda en Obsidian y anotar qué se ve: navegación, enlaces rotos, cómo aparecen los YAML *sidecar* y si previsualiza el PDF.
- **Entregable:** `docs/estado-fase2.md`, con lo verificado, lo roto y lo no probado claramente separados.

**Hecho (2026-10-19):** ver `docs/estado-fase2.md`. Hallazgo principal: el `Connection error` con Ollama era un **OOM-kill** de `ollama.service` al cargar `qwen3:8b`, que además corría con `n_ctx = 4096` por defecto. (La lectura previa, "`ollama ps` sin modelos", era errónea: `ps` solo lista los modelos cargados en memoria.)

---

## T1 — Diagnóstico inmediato con `wiki ask --debug`

Herramienta existente:
- `uv run wiki ask --debug "<pregunta>"`, con `--full` para no abreviar.
- Vía HTTP: `"debug": true` emite los eventos SSE `debug_llm_input`, `debug_tool_result` y `debug_llm_output`.

Muestra la entrada completa al LLM, lo que devolvió BM25 frente a lo que realmente se le pasó al modelo (con ✂️ cuando hay recorte), los fragmentos que el modelo **no** vio y la salida del LLM.

### Protocolo

1. **Dejar el LLM operativo y registrar la configuración usada.** Hay dos opciones:
   - Ollama: comprobar que el modelo **cabe en memoria** (`wiki doctor` lo avisa) y **fijar `num_ctx` de forma explícita** en un Modelfile o con `OLLAMA_CONTEXT_LENGTH`, declarándolo en `WIKI_LLM_NUM_CTX`. Ollama trae por defecto una ventana de contexto pequeña y recorta el prompt en silencio. Ese sería un tercer recorte, invisible incluso para `--debug`. Verificar también el manejo del modo *thinking* de Qwen3, que consume tokens y puede ensuciar la salida.
   - Groq: `WIKI_LLM_PROVIDER=groq`; la clave ya está en `.env`.
2. **Juntar de 10 a 15 preguntas que hoy fallen.** "¿Quién fundó Rapture y por qué?" es `unanswerable`: `DOC-000001` es el sermón *El Rapto*, así que lo correcto es responder "EVIDENCIA INSUFICIENTE".
3. **Correr cada una con `--debug --full`** y clasificarla:

   | Dónde está el texto esperado | Fallo |
   |---|---|
   | No aparece en lo que devolvió BM25 | **A** (búsqueda) |
   | Aparece en BM25, pero está marcado ✂️ o en "fragmentos que el LLM NO vio" | **D** (recorte) |
   | El LLM lo vio y paró sin buscar lo demás | **B** |
   | El LLM lo vio y la respuesta lo omite o lo deforma | **C** (modelo/prompt) |

4. **Repetir las que fallen por C con el otro proveedor** (qwen3:8b ↔ Groq). Si mejora claramente, el modelo es parte del problema.
5. **Entregable:** `docs/diagnostico-T1.md` con una tabla pregunta → fallo → evidencia. Estas preguntas se convierten en la **semilla del dataset de F2-E5**.

### Arreglos inmediatos permitidos en T1

Son pequeños, no cambian el algoritmo y cada uno se respalda con pruebas:
- `wiki doctor` y `/health` verifican que el LLM **responde y que el modelo está disponible**, no solo que hay configuración. Para Ollama: servicio arriba, modelo descargado y `num_ctx` configurado.
- Si el LLM falla, el chat responde con un error claro y ofrece el modo sin LLM (fragmentos con citas). Nada de "Connection error" crudo.
- Los volcados de depuración se guardan en `data/traces/` con retención, no en `/tmp`.
- `max_tool_chars`, el umbral de `compact_turn` y `num_ctx` pasan a ser configuración visible y se registran en cada ejecución.

---

## F2-E1 — Observabilidad: auditoría y contrato de eventos

**Alcance restringido:** este epic y el F2-E2 **no modifican** BM25, el chunking, la estrategia de recuperación, el comportamiento de los agentes, los prompts ni la generación de respuestas.

### Preguntas que la observabilidad debe poder responder

- ¿Qué ocurrió en una ejecución, en orden cronológico?
- ¿Cuánto tardó cada etapa y dónde está la latencia?
- ¿Qué herramientas se ejecutaron y con qué resultado?
- ¿Qué documentos y fragmentos recuperó BM25, y con qué puntuaciones?
- ¿Qué evidencia recibió el LLM y cuál usó en la respuesta?
- ¿Qué errores, reintentos, *timeouts* o fallas de dependencias hubo (Docling, SQLite, LLM)?
- ¿Cómo evolucionan el rendimiento y la estabilidad?

### Tarea 1 — Auditoría (`docs/observabilidad/auditoria.md`)

Inventario de lo que **realmente** se registra hoy:
- Eventos `structlog` por módulo, con sus campos.
- Tabla `events` del registro.
- Eventos SSE de ingesta y de chat.
- Salida de `/health` y de `wiki doctor`.
- Trazas de LangGraph disponibles: `stream`, `debug` y *callbacks*.
- **`wiki ask --debug` y los eventos SSE `debug_*`**, que ya existen. El contrato debe **absorberlos**, no duplicarlos: el modo debug pasa a ser una *vista* de la traza protegida (contenido completo) sobre los mismos eventos del contrato.

Para cada pregunta de la lista anterior: ¿se puede responder hoy? ¿Con qué dato? ¿Qué falta? Señalar también duplicaciones y datos sensibles que hoy se registren (prompts, contenido de documentos, secretos).

### Tarea 2 — Contrato común de eventos (`docs/observabilidad/contrato.md` + `ADR-019`)

**Identificadores de correlación** (en todos los eventos donde apliquen):

| Campo | Origen |
|---|---|
| `request_id` | *Middleware* FastAPI. Se acepta `X-Request-ID` entrante o se genera uno. |
| `trace_id`, `span_id` | Si se adopta OpenTelemetry. Si no, el `trace_id` interno es igual al `request_id`. |
| `run_id` | Una ejecución de un grafo (ingesta o chat). |
| `thread_id` | Conversación del chat, o `job_id` en la ingesta. |
| `job_id`, `workspace_id`, `doc_id` | Contexto de dominio. |
| `operation`, `component` | Por ejemplo, `operation=search`, `component=retrieval.fts5`. |
| `start_time`, `duration_ms`, `status` | `status ∈ {ok, functional_error, infra_error, timeout, cancelled}` |
| `error_type`, `error_code` | Catálogo normalizado, por ejemplo `DOCLING_TIMEOUT`, `FTS_QUERY_SYNTAX`, `LLM_RATE_LIMIT`. |

**Catálogo de eventos** (nombres estables, versionados):

- `http.request`
- `graph.run`
- `graph.node`
- `tool.call`
- `retrieval.search`
- `retrieval.read`
- `llm.call`
- `docling.convert`
- `context.assemble`: lo que entra al LLM en cada paso, con caracteres y tokens totales y por componente (system, historial, resultados de herramientas).
- `context.truncate`: cada recorte, con su causa (`max_tool_chars`, `compact_turn`, `num_ctx`), el tamaño antes y después, y los `chunk_id` afectados.
- `sqlite.op`
- `ingest.transition`
- `index.publish`
- `chat.answer`
- `citation.verify`

**Registro de recuperación** (`retrieval.search`). Es la pieza que necesita la evaluación:

```json
{
  "event": "retrieval.search", "run_id": "...", "thread_id": "...", "workspace_id": "default",
  "tool": "search_knowledge", "strategy": "bm25-fts5", "params": {"top_k": 8, "mode": "or", "weights": [2.0, 1.5, 1.0]},
  "query_ref": "q:3f9a…",
  "candidates": 37, "returned": 8,
  "results": [{"chunk_id": "DOC-000001@v1#c0003", "doc_id": "DOC-000001", "score": 7.42, "rank": 1}],
  "duration_ms": 4.1, "status": "ok"
}
```

**Registro de respuesta** (`chat.answer`):
- proveedor, modelo y parámetros (`num_ctx`, temperatura, límites de recorte);
- consultas ejecutadas;
- `chunk_id` recuperados, **entregados al LLM** y recortados;
- `chunk_id` leídos;
- `chunk_id` citados;
- citas verificadas y no verificadas;
- referencias inexistentes;
- `evidence_insufficient`;
- respuesta sin citas cuando eran obligatorias;
- pasos;
- terminación por presupuesto.

**Regla:** se distinguen las métricas técnicas de las de calidad. Que una cita exista no significa que la respuesta sea correcta; la calidad pertenece a la evaluación (F2-E5).

**Privacidad y retención** (parte del contrato):
- **Por defecto no se registran** el texto de la consulta, el prompt, el contenido de los fragmentos ni las respuestas: se registran `query_ref` (hash) e identificadores.
- Un **modo de traza protegida** (`WIKI_TRACE_CONTENT=local`) guarda el texto completo **solo en el almacenamiento local de trazas**, con retención corta configurable (por ejemplo, 7 días). La evaluación y la depuración lo usan.
- Los secretos y credenciales se redactan siempre, antes de escribir o exportar.
- Nada sale del equipo sin autorización explícita. LangSmith y cualquier exportador externo están desactivados por defecto.

### Tarea 3 — ADR de herramientas (`ADR-020`), decisión con evidencia

| Herramienta | Qué aportaría | Decisión inicial |
|---|---|---|
| `structlog` | Logs JSON correlacionados | **Se mantiene** (ya existe). |
| Almacén local de trazas | Reconstruir una ejecución; insumo de la evaluación | **Sí**: `data/db/telemetry.sqlite` (separado del índice FTS5 y del registro) o JSONL rotado. Justificarlo en la ADR. |
| OpenTelemetry (SDK + instrumentación FastAPI) | Spans estándar, propagación de contexto, exportable más adelante | **Evaluar**: adoptarlo si el costo es bajo, porque deja la puerta abierta a Jaeger o Grafana Tempo sin reescribir. |
| Prometheus `/metrics` | Series temporales operativas | **Diferido a F2-E8**, según el resultado de la auditoría. |
| Grafana | Paneles | **Diferido a F2-E8.** |
| Jaeger / Collector | Explorar trazas distribuidas | **Solo si** el visor local (F2-E2) no alcanza. |
| LangSmith | Inspección de grafos y llamadas LLM | **Opcional**, desactivado por defecto; solo con datos no sensibles. |

Criterio de la ADR: qué pregunta de la lista resuelve cada herramienta que no resuelva algo ya existente, el costo operativo (Docker local) y el riesgo de privacidad.

**Aceptación de F2-E1:** auditoría, contrato y ADR revisados y aprobados por mí. **No se instala nada nuevo en este epic.**

---

## F2-E2 — Observabilidad: instrumentación local

- **Puerto `Telemetry`** en `application/ports`, con *spans* y eventos. Adaptadores: `structlog` + almacén local (+ OpenTelemetry si la ADR lo aprueba). Los nodos y casos de uso no conocen la tecnología concreta.
- **Instrumentar:**
  - *middleware* HTTP (con `request_id`);
  - envoltorio de nodos de LangGraph (duración, estado, transición);
  - herramientas;
  - búsqueda FTS5 (`retrieval.search` completo);
  - lecturas de sección;
  - llamadas al LLM (latencia, tokens si el proveedor los entrega, reintentos);
  - Docling (envío, *polling*, resultado);
  - operaciones SQLite relevantes;
  - publicación e indexación.
- **Visor mínimo de ejecución:** `GET /runs/{run_id}` y `wiki trace <run_id|thread_id>`. Muestran la línea de tiempo con la duración por nodo y herramienta, las búsquedas con resultados y puntuaciones, la evidencia leída y citada, y los errores. `wiki ask --debug` queda como atajo de esta misma vista en tiempo real.
- **Panel de depuración en el frontend:** muestra los eventos `debug_*` actuales, migrados al contrato, solo cuando el modo debug está activo. Por pregunta se ven las búsquedas, los fragmentos entregados vs recortados, el tamaño del contexto y la salida del LLM. Es la vista más útil para el laboratorio y reemplaza la necesidad inmediata de Grafana.
- **Degradación segura:** si el almacén de trazas o un exportador falla, el chat y la ingesta siguen funcionando (escritura no bloqueante, cola acotada, se descarta con advertencia).
- **Pruebas:**
  - correlación completa de una pregunta (HTTP → grafo → herramientas → respuesta) con el mismo `request_id` y `run_id`;
  - duración registrada por nodo;
  - redacción de secretos;
  - no se registra contenido con `WIKI_TRACE_CONTENT=off`;
  - falla del almacén de trazas sin efecto funcional;
  - **resultados de búsqueda idénticos con y sin instrumentación**.

**Aceptación:** con `wiki trace` puedo reconstruir cualquier pregunta del chat y ver qué consultó, qué encontró con qué puntuación, qué leyó, qué citó y cuánto tardó cada paso.

---

## F2-E3 — Contrato de la bóveda Obsidian

### Metadatos (ADR-021, reemplaza a ADR-007): modelo híbrido

| Ubicación | Contenido | Quién escribe |
|---|---|---|
| `metadata/<DOC>.yaml` (*sidecar*) | Todo lo del sistema: hashes, procedencia, ingesta, validación, fidelidad, chunking, publicación, historial de revisiones. | Solo el sistema. |
| *Front matter* del `.md`: claves del sistema | `id`, `title`, `type`, `source` (enlace al original), `format`, `version`, `verification`, `published` | El sistema las **regenera**. Si se editan, se restauran y se registra una advertencia. |
| *Front matter* del `.md`: claves de usuario | `tags`, `aliases`, `related`, `notes` y cualquier clave que no sea del sistema | El usuario, desde Obsidian. Se preservan y se copian al *sidecar* bajo `user:`. |

- `content.sha256` se calcula **solo sobre el cuerpo**, sin el *front matter* ni los bloques generados.
- El *parser* del *front matter* es tolerante, porque Obsidian reordena y reformatea las propiedades.
- Con las propiedades se pueden usar las vistas nativas de Obsidian (panel de propiedades, Bases) sin plugins.

### Estructura (una bóveda por workspace)

```text
data/workspaces/<ws>/            ← se abre como bóveda en Obsidian
├── index.md                     # MOC principal (generado)
├── docs/<DOC>.md                # página canónica convertida
├── notes/                       # notas humanas (se indexan como type: note)
├── concepts/                    # futuro: páginas derivadas por LLM (derived: true)
├── sources/<DOC>/<sha12>__<nombre>   # originales (Obsidian previsualiza PDF e imágenes)
├── _system/                     # metadata/, artifacts/, reports/, staging/, quarantine/
└── .obsidian/                   # se ignora en el indexado y en el watcher
```

La migración desde la estructura actual se hace con un script. Después se ejecutan `validate-corpus` y `reindex`, y deben pasar.

### Navegación

- **Enlaces Markdown relativos estándar.** En Obsidian: *Use [[Wikilinks]]* = off y *New link format* = relative path. El *parser* acepta `[[...]]` con una advertencia.
- **Bloques generados entre marcadores.** Quedan excluidos del hash, de la fidelidad y del índice:
  ```markdown
  <!-- wiki:header:start -->
  > Original: [Rapture.pdf](../sources/DOC-000001/152f93757350__Rapture.pdf) · v1 · verificado
  <!-- wiki:header:end -->
  …cuerpo canónico…
  <!-- wiki:related:start -->
  ## Relacionados
  - [Otro documento](DOC-000002.md) — similitud léxica
  <!-- wiki:related:end -->
  ```
- **`index.md` (MOC):**
  - documentos por formato y fecha, con su estado de verificación;
  - notas humanas;
  - enlaces rotos pendientes.
- **Citas del chat:** además del visor web, un enlace `obsidian://open?vault=<ws>&file=docs/<DOC>.md` (opcional).

**Aceptación:**
- Desde `index.md` se llega a cada documento, a su original y a sus relacionados, sin enlaces rotos.
- Las propiedades se ven en el panel de Obsidian.
- `validate-corpus` y `reindex` pasan después de la migración.

---

## F2-E4 — Sincronización de ediciones

### Contrato de edición (ADR-022)

| Zona | ¿Editable en Obsidian? | Qué hace el sistema |
|---|---|---|
| `docs/` (conversiones; hoy `knowledge/`) | Sí, como **corrección curada** | Crea `vN+1` con `edited_by: human` y guarda el diff. Revalida la estructura y la fidelidad **contra el original**, para detectar borrados accidentales. Actualiza el *sidecar* y reindexa. Si la fidelidad cae bajo el umbral, el documento pasa a `NEEDS_REVIEW` y el índice conserva la versión anterior. |
| `notes/` | Libre | Valida la estructura e indexa como `type: note`. El agente lo distingue de una fuente al citar. |
| Bloques `wiki:*`, claves del sistema, `_system/` | No | Se regeneran o restauran, con una advertencia. |
| `sources/` | No | Si cambia un hash, se alerta. Un original nuevo entra por la ingesta. |

### Mecanismo

- **Watcher** (`watchfiles`, con ADR):
  - *debounce* de unos 2 s;
  - ignora `.obsidian/`, `_system/` y los archivos temporales;
  - **nunca escribe**: solo encola un trabajo en la **misma cola secuencial** del workspace.
- **Grafo de ingesta:** nueva entrada `from_edit`, que recorre `normalize → validate → review_gate → commit → chunk → index → publish`.
- **Conflictos:**
  - antes de reescribir un `.md`, el sistema compara el hash actual con el último conocido;
  - si difieren, primero procesa la edición;
  - nunca se pierde un cambio del usuario.
- **Reconciliación:** al arrancar y con `wiki sync`, cubre las ediciones hechas con el servidor apagado.
- **Renombrar o mover en Obsidian:** manda el `id` del *front matter*. Se actualizan las rutas y los enlaces entrantes.
- **Observabilidad:** cada sincronización emite `ingest.transition` con `trigger=edit`.

**Aceptación:**
- Editar un párrafo deja la nueva versión buscable en segundos.
- Borrar media página termina en `NEEDS_REVIEW`, y el chat sigue usando la versión previa.
- Editar con el servidor apagado y reiniciar reconcilia el cambio.
- Nunca se pierde una edición.

---

## F2-E5 — Evaluación: línea base (ex E8)

### Dataset (`eval/datasets/<nombre>.yaml`)

```yaml
- id: q001
  question: "¿Cuál es el monto total informado para 2025 y qué incluye?"
  type: multi_part            # single_fact | numeric_table | multi_part | multi_section | cross_doc | unanswerable
  answer_points:
    - "monto total 2025 = X"
    - "incluye A y B"
  evidence:                   # doc + cita textual (robusto al re-chunking)
    - {doc_id: DOC-000001, quote: "texto literal del documento", grade: 2}
```

- La evidencia se ancla por **cita textual**: se mapea a fragmentos en tiempo de evaluación, así que cambiar el chunking no obliga a rehacer el dataset.
- Para empezar: 40–60 preguntas sobre `Rapture.pdf` y 3–5 documentos propios, cubriendo todos los tipos. **Al menos el 15 % deben ser `unanswerable`.**

### Métricas en tres niveles

Se calculan desde las trazas de F2-E2: `retrieval.search` y `chat.answer`.

| Nivel | Métricas | Diagnóstico |
|---|---|---|
| Búsqueda (`search_knowledge` aislado) | Recall@K, Precision@K, MRR, nDCG@K, latencia p50/p95 | Fallo **A** |
| Evidencia **entregada al LLM** (después de los recortes) | Recall de evidencia entregada, caracteres y tokens recortados, uso del contexto | Fallo **D** |
| Evidencia reunida por el agente | Recall de evidencia, pasos, ¿leyó la sección completa? | Fallo **B** |
| Respuesta | Cobertura de `answer_points`, precisión de citas, abstención correcta en `unanswerable`, afirmaciones sin respaldo | Fallo **C** |

- **Clasificador automático por pregunta:**
  - **A:** la evidencia *gold* no aparece en ninguna búsqueda;
  - **D:** apareció en la búsqueda, pero se recortó antes de llegar al LLM;
  - **B:** apareció en los resultados, pero no se leyó ni se citó;
  - **C:** se leyó, pero faltan puntos en la respuesta.
- **Cobertura de puntos:** la mide un LLM juez con rúbrica y salida estructurada, más una revisión manual del 20 %.
- **CI:** las métricas de búsqueda son deterministas y sirven de umbral de regresión. La evaluación de respuestas se corre a demanda con `wiki eval --answers`.
- **El modelo es una dimensión de la evaluación.** La línea base se corre al menos con `qwen3:8b` (Ollama, `num_ctx` fijado) y con el modelo de Groq, con el mismo corpus y las mismas preguntas. Así se sabe cuánto del fallo C es del modelo y cuánto del prompt o del grafo.
- **Entregable:** `eval/runs/<fecha>-baseline/` con la configuración, los resultados y la **distribución A/B/C/D por modelo**. Esa distribución decide si se prioriza F2-E6 o F2-E7.

---

## F2-E6 — Chat agéntico v2

Este flujo reemplaza el grafo de chat descrito en §18 del brief.

```mermaid
flowchart TD
  S([START]) --> analyze[analyze_question<br/>descompone en sub-preguntas]
  analyze --> plan[plan_queries<br/>2-3 variantes por sub-pregunta]
  plan --> search[search<br/>multi-query paralela + fusión RRF]
  search --> read[read_evidence<br/>sección completa / vecinos]
  read --> assess[assess_coverage<br/>¿cada sub-pregunta tiene evidencia?]
  assess -->|faltan puntos y queda presupuesto| refine[refine<br/>reformular, otro doc, get_related]
  refine --> search
  assess -->|cubierto o sin presupuesto| synth[synthesize<br/>respuesta por puntos]
  synth --> verify[verify<br/>citas + cobertura]
  verify -->|falla y reparación < 1| synth
  verify --> final([finalize])
```

| Nodo | Directriz |
|---|---|
| `analyze_question` | Salida estructurada: `sub_questions[]` con id, texto y tipo esperado (cifra, lista, definición, comparación). Una pregunta simple genera una sola sub-pregunta. |
| `plan_queries` | Variantes léxicas: términos del dominio, sinónimos, cifras y nombres propios literales. |
| `search` | En paralelo con `Send`. Fusión **RRF**, deduplicación por `chunk_id` y top-K amplio (por ejemplo, 20) antes de filtrar. |
| `read_evidence` | Trae la sección completa o los fragmentos vecinos (ordinal ±1), sobre todo con tablas o cifras. |
| `assess_coverage` | Marca cada sub-pregunta como `covered`, `partial` o `missing`, con los `chunk_id` que la respaldan. **Cura el fallo B:** no se puede terminar con puntos en `missing` si queda presupuesto. |
| `refine` | Reformular → documentos no consultados → `get_related` → `get_document` (esquema de secciones). |
| Presupuesto | `max_rounds` (3), `max_tool_calls` y un tiempo máximo. Al agotarse, sintetiza con lo que tiene y declara los vacíos. |
| `synthesize` | **Una sección por sub-pregunta.** Cada afirmación lleva su cita `[DOC@v#c]`. Si falta evidencia: "No encontré evidencia sobre X". Las cifras se copian literales. |
| `verify` | Revisa que las citas existan en la evidencia y **la cobertura** (cada sub-pregunta respondida o declarada sin evidencia). Una reparación como máximo. |

- **Gestión del contexto (cura el fallo D):**
  - la evidencia vive en el **almacén de evidencia del estado** (`evidence`), no en el historial de mensajes;
  - `synthesize` recibe **explícitamente** la evidencia seleccionada por sub-pregunta, en vez de depender de lo que sobrevivió en los mensajes;
  - `compact_turn` puede compactar el historial, pero **nunca descarta texto de evidencia que vaya a citarse**;
  - el presupuesto se mide en **tokens** y relativo a la ventana del modelo configurado (`num_ctx` en Ollama, límite del proveedor), no en caracteres fijos;
  - si la evidencia no cabe, se prioriza por sub-pregunta y por *score*, y lo que queda fuera se declara en la respuesta y en `context.truncate`;
  - `max_tool_chars` deja de cortar a mitad de un fragmento: se devuelven fragmentos completos hasta el presupuesto y el resto queda como lista de `chunk_id` que el agente puede pedir con `get_section`.
- **Modelos por nodo (opcional, medido):** un modelo liviano para `analyze`, `plan` y `assess`, y uno más capaz para `synthesize`. Se configura por nodo y se evalúa en F2-E5.
- El estado expone `sub_questions`, `coverage`, `queries_run` y `evidence`, y los emite al contrato de eventos (F2-E1).
- Se mantienen el modo sin LLM y el aislamiento por workspace.
- **Aceptación:**
  - mejora la cobertura de `answer_points` y el recall de evidencia frente a la línea base;
  - no empeora la precisión de citas ni la abstención;
  - se reporta la latencia p95.

---

## F2-E7 — BM25 y consultas (cada ítem es un experimento medido)

| Experimento | Hipótesis |
|---|---|
| Pesos por columna `bm25(title, headings, content)`, búsqueda en grilla | Los títulos y encabezados son señales fuertes. |
| Prefijar `heading_path` al texto indexado | A los fragmentos sin contexto se les escapan coincidencias. |
| **Stemming en español** (columna stemizada, por ejemplo con `snowballstemmer`) | El índice no aplica stemming (`unicode61`) y el único stemmer de FTS5 es `porter` (inglés): hoy "ventas" no coincide con "venta". |
| Tokenizador `trigram` como columna experimental | Ayuda con cifras parciales, códigos y errores de OCR. |
| `OR` vs `AND` vs `OR` con refuerzo para frases | Equilibrio entre precisión y recall. |
| Tamaño de fragmento (800 / 1800 / 3000) y solapamiento | Granularidad vs contexto. |
| Búsqueda en dos niveles: documento → fragmentos | Útil con muchos documentos (workspaces). |

Un cambio pasa a ser la configuración por defecto solo si mejora Recall@K o MRR sin degradar nDCG. Cada corrida se registra en `eval/runs/`.

---

## F2-E8 — Observabilidad: métricas y paneles (condicionado a ADR-020)

Solo si la auditoría muestra la necesidad de series temporales e históricos:

- **`/metrics` compatible con Prometheus.** Etiquetas de **cardinalidad acotada**: endpoint, método, código, grafo, nodo, herramienta, proveedor, modelo, estado, workspace. **Nunca** `request_id`, `thread_id`, consultas, nombres de documentos ni `chunk_id`. La distribución de puntuaciones BM25 va en las trazas o como histograma, no como etiqueta.
- **Métricas por área:**

  | Área | Métricas |
  |---|---|
  | API | Peticiones, latencia p50/p95/p99, errores, peticiones activas, *timeouts*, conexiones y errores SSE. |
  | LangGraph | Ejecuciones por estado, duración total y por nodo, pasos, llamadas a herramientas, errores y reintentos, cortes por presupuesto. |
  | Recuperación | Búsquedas, latencia, candidatos y fragmentos devueltos, búsquedas sin resultados, reformulaciones, errores de indexación. |
  | LLM | Llamadas, latencia, errores, *timeouts*, tokens de entrada/salida, costo estimado (solo con precios confiables). |
  | Ingesta | Documentos por estado, duración por etapa, errores de Docling, fragmentos por documento, tamaño de la cola y antigüedad de trabajos pendientes. |
  | Recursos | Salud y latencia de SQLite, Docling y LLM; disco; CPU y memoria del proceso; tamaño de las bases. |

- **Grafana** (Docker Compose local), con seis paneles:
  1. System Overview
  2. Agent Execution
  3. Information Retrieval
  4. Document Ingestion
  5. LLM Performance
  6. Infrastructure
- **Alertas solo accionables:** tasa de errores alta, latencia degradada sostenida, dependencia caída, cola acumulada.
- **Retención:** logs configurables, métricas agregadas de largo plazo, trazas detalladas cortas.
- Si se adoptó OpenTelemetry: Collector y Jaeger (o Tempo) **solo** si el visor local ya no alcanza.

**Aceptación:**
- Las métricas están disponibles sin etiquetas de alta cardinalidad.
- Los paneles permiten identificar latencias, errores y degradaciones.
- Si se cae Prometheus o Grafana, nada funcional se interrumpe.

---

## F2-E9 — Servidor MCP

- Las mismas herramientas del chat (`search_knowledge`, `get_section`, `get_document`, `get_related`, `list_documents`) más `list_workspaces`. Reutiliza los casos de uso.
- Transportes: stdio (Claude Code y Desktop) y HTTP *streamable*. El workspace se fija por configuración o parámetro; nunca se mezclan workspaces.
- Solo lectura. El contenido se marca como dato, no como instrucción.
- Emite los mismos eventos `tool.call` y `retrieval.search` del contrato.
- MCP es la **interfaz**; BM25 sigue siendo el motor.
- **Aceptación:** Claude Code conectado vía MCP responde una pregunta del dataset citando `chunk_id` válidos.

## F2-E10 — Búsqueda híbrida (experimental, condicionada)

Solo si F2-E5 o F2-E7 muestran un grupo de consultas semánticas con recall bajo:
- adaptador vectorial detrás de `SearchIndex`;
- *embeddings* multilingües;
- RRF con BM25;
- la misma evaluación;
- reranking como experimento separado.

---

## Preguntas abiertas (con valor por defecto)

| # | Pregunta | Por defecto |
|---|---|---|
| P1 | ¿Vas a corregir las conversiones en Obsidian o principalmente escribir notas propias que las enlacen? | Ambas, con el contrato de F2-E4. |
| P2 | ¿Enlaces estándar o `[[wikilinks]]`? | Estándar relativos. |
| P3 | ¿Una bóveda por workspace o una sola bóveda con carpetas? | Una por workspace. |
| P4 | ¿Originales dentro de la bóveda o fuera? | Dentro (`sources/`). |
| P5 | Presupuesto del chat v2: ¿latencia o exhaustividad? | `max_rounds=3`, p95 < 20 s. |
| P6 | ¿Se guarda el texto de consultas y respuestas en las trazas locales? | Sí, solo en modo protegido local, con 7 días de retención. |
| P7 | ¿OpenTelemetry desde F2-E2 o solo el almacén local? | Decidir en ADR-020 tras la auditoría. |
| P8 | Proveedor por defecto del chat: ¿Ollama local (privacidad, sin costo) o Groq (mejor síntesis, datos salen del equipo)? | Groq para desarrollo y evaluación con documentos no sensibles; Ollama para documentos sensibles. Lo decide la línea base por modelo. |
| P9 | ¿Panel de depuración en el frontend ahora o después del contrato de eventos? | Ahora, versión mínima sobre los eventos `debug_*`; se migra al contrato en F2-E2. |

---

## Primer prompt para Claude Code

```text
Lee docs/BRIEF.md y docs/FASE2.md. Modo plan.
Ejecuta T0, T1 y F2-E1 (solo auditoría, contrato de eventos y ADR-019 y ADR-020).
T1: con el LLM operativo (Ollama con num_ctx explícito o Groq), corre wiki ask --debug --full
sobre las preguntas que fallan y clasifícalas en A/B/C/D en docs/diagnostico-T1.md.
No instales dependencias nuevas ni modifiques lógica funcional (salvo los arreglos inmediatos de T1).
Entrega: docs/estado-fase2.md, docs/diagnostico-T1.md, docs/observabilidad/auditoria.md,
docs/observabilidad/contrato.md y docs/adr/ADR-019 y ADR-020, con la salida real de las pruebas.
Espera mi aprobación antes de F2-E2.
```

---

## ADR de esta fase

| ADR | Tema | Estado |
|---|---|---|
| ADR-023 | Expansión de consulta por raíz (Snowball) (F2-E7) | aceptada |
| ADR-024 | Servidor MCP de solo lectura (F2-E9) | aceptada |
| ADR-018 | Depuración del chat: volcados locales, ventana declarada y respaldo ante falla del LLM (T1) | aceptada |
| ADR-019 | Contrato común de eventos de observabilidad (F2-E1) | aceptada |
| ADR-020 | Herramientas de observabilidad (F2-E1) | aceptada |
| ADR-021 | Bóveda Obsidian: metadatos híbridos y páginas envueltas (F2-E3, modifica ADR-007) | aceptada |
| ADR-022 | Ediciones manuales desde Obsidian, detección por hash (F2-E4) | aceptada |
