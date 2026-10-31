# ADR-030 — Fichas (resúmenes jerárquicos generados) para preguntas amplias

- **Estado:** aceptada
- **Fecha:** 2026-10-28
- **Contexto:** "¿qué es el quinto sello?" fallaba (ADR-029). La respuesta a una pregunta amplia está repartida
  en todo el documento y ningún fragmento la resume. El usuario pide preguntas dinámicas, sin reglas por tipo
  de pregunta, y **solo LLM local**.

## Decisión

1. **Generación map-reduce** (`application/use_cases/summaries.py`, `domain/summaries.py`):
   - Una ficha por pasaje de unos 9000 caracteres. El pasaje se corta en límites de sección.
   - Una ficha del documento, que se genera a partir de las fichas de los pasajes. La entrada se limita a
     1800 palabras para no forzar a Ollama a recargar el modelo con más contexto, que fue lo que provocó un
     corte por memoria.
   - Cada afirmación cita `[cNNNN]` y las citas se validan contra el pasaje. Si un pasaje no tiene ninguna cita
     válida, se reintenta y después se omite.
2. **Nunca se citan.** Las fichas orientan al modelo. El chat solo cita fragmentos reales: verify_citations
   exige que el `chunk_id` esté en la evidencia, y la evidencia solo la aportan las lecturas reales.
3. **Artefacto `artifacts/<DOC>/v<N>.summaries.json`:** derivado, pero costoso de producir.
   - `wiki reindex` lo reutiliza sin LLM.
   - Queda desactualizado si cambia el cuerpo del documento, por ejemplo por una edición en Obsidian.
   - El avance se guarda **pasaje por pasaje** en `….partial.json`. Si el proceso se corta, al relanzar sigue
     desde el pasaje siguiente.
4. **Capa aparte en `index.sqlite`:** tablas `summaries` y `summaries_fts`, con el mismo respaldo por empate
   (ADR-029) y rerank (ADR-028).
5. **Búsqueda previa del chat:** además de BM25, entrega un **paquete de orientación**. Es genérico: no depende
   de la pregunta ni del documento.
   - La ficha del documento más pertinente, que trae la tesis.
   - La ficha del pasaje más pertinente, que trae el detalle.
   - La lectura íntegra de los 2 fragmentos que esa ficha más cita.
   - Herramienta `get_overview` para el agente y para MCP.
6. **Cuándo se generan:**
   - Con `wiki summarize [DOC…|--all]`. Sin argumentos muestra el estado y no carga ningún modelo.
   - Automáticamente, por el worker del servidor, tras `WIKI_SUMMARY_IDLE_S` sin trabajo. Va de a un documento,
     cede si llega una ingesta y, si falla, reintenta con espera creciente. Nunca bloquea una publicación.
7. **Modelo:** `WIKI_SUMMARY_MODEL`, del mismo proveedor que el chat. El usuario eligió **solo local**:
   `qwen3-4b-8k`.

## Evidencia (2026-10-28, CPU sin GPU, 16 GB de RAM)

**Generación de *El Quinto Sello*** (45 páginas, 104 fragmentos):
- 18 pasajes, de 3,5 a 6 minutos cada uno según la memoria libre: unos 90 minutos en total.
- 17 pasajes con ficha. Uno (g010) no logra citas válidas en ningún intento.
- Dos cortes por memoria durante la generación:
  - El primero cortó el proceso y lo perdió todo; de ahí el guardado pasaje por pasaje.
  - El segundo fue un OOM de Ollama al recargar con 16 k de contexto; de ahí el tope de entrada del paso final.
- Contenido verificado a mano:
  - La ficha del pasaje 9 dice que el Quinto Sello "no representa a los mártires de la Iglesia primitiva,
    sino a Israel", fiel al texto (párrafos 215–221).
  - La ficha del documento recoge esa tesis.

**Evidencia que entrega la búsqueda previa** (`wiki eval --delivery`, sin LLM; `WIKI_AGENT_PREFETCH_READ=1`
como en el `.env` del usuario):

| Configuración | temas-v1 (amplias) | base-v1 (puntuales) |
|---|---|---|
| Sin fichas | 16,7 % | 78,4 % |
| Con 1 ficha (primera versión) | 16,7 % | 78,4 % |
| **Con paquete de orientación** | **66,7 %** | 78,4 % |

- En temas-v1, las 3 preguntas sobre El Quinto Sello reciben ahora la evidencia.
- Las 2 preguntas sobre El Rapto siguen en 0 porque ese documento aún no tiene fichas.

**Respuesta real** (`wiki ask "¿Qué es el quinto sello?"` con qwen3-4b-8k y la primera versión del paquete):
- Tardó 9 minutos.
- Citó páginas correctas (52–55) y la idea de Israel cegado y de las almas conscientes.
- No formuló con claridad la tesis central.
- Pendiente: repetir la prueba con el paquete de orientación.

## Consecuencias

- Con solo LLM local, generar fichas cuesta unos **2 minutos por página de PDF** en este equipo, en el
  servidor y fuera de horario. Responder cuesta de 3 a 9 minutos por pregunta.
- La calidad final queda limitada por el modelo de 4B. Si hiciera falta, cambiar `WIKI_LLM_MODEL` /
  `WIKI_SUMMARY_MODEL` a un proveedor más capaz no requiere cambios de código.
- Riesgo de alucinación en una ficha: se mitiga con citas obligatorias y validadas, con la marca "RESUMEN
  GENERADO" y porque las fichas nunca se citan.
