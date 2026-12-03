# ADR-034 — Decisiones de cierre de la búsqueda (reformulación, embeddings, chat v2, fichas)

- **Estado:** aceptada.
- **Fecha:** 2026-12-02
- **Contexto:** la lista de cierre de la memoria dejaba cuatro decisiones abiertas (C–F). El usuario pidió
  revisarlas sin consultarle salvo dudas fuertes. C tiene su propia ADR (ADR-033).

## Decisiones

- **D — Reformulación de consultas con el LLM: DESCARTADA.** Experimento (LLM del servidor, `gemma4:26b`):
  3 consultas alternativas por pregunta, fusionadas con RRF a la consulta original, sobre 86 preguntas de los
  5 datasets. Evidencia entregada: **72/86 → 67/86**. Rescata q07, q36, q44 y p13, pero rompe otras 8 (q01,
  q14, q22, q28, q33, p08, p12, u09): el modelo reescribe con sinónimos que desplazan al pasaje correcto. No
  rescata q03 (la brecha «dividía la noche»/«vigilias» sigue). Costo extra: una llamada al LLM por pregunta.
  No se reabre sin un método distinto (p. ej. reformular solo cuando la búsqueda sale con puntajes bajos).
- **E — Embeddings ONNX: CERRADA.** Hecha en ADR-031 (híbrido activo).
- **F — Spike `create_agent` / chat v2 (orquestador/workers): APLAZADA.** El grafo actual con búsqueda previa
  funciona con el modelo del servidor. Se reabre solo si `wiki eval --answers` muestra fallos de varios pasos
  (preguntas que comparan o combinan documentos).
- **Fichas (ADR-030): se generan con el servidor remoto**, no con el Ollama de este equipo (regla del usuario).
  `WIKI_SUMMARY_MODEL` se pasa por entorno; vacío = fichas desactivadas. Los cuatro documentos tienen ficha
  (pdf ×3 y docx ×1, ~25 s por pasaje).

## Resultado medido de las fichas completas (evidencia entregada, sin LLM)

| Dataset | sin fichas de DOC-1/2/4 | con fichas de los 4 |
|---|---|---|
| temas-v1 | 0,833 | **1,000** |
| entre-docs-v1 | 0,60 | **0,80** |
| base-v1 / parafrasis-v1 / propias-v1 | 0,865 / 0,789 / 0,842 | igual |

La ficha entregada es del documento correcto en 79–100 % de los casos (antes 33 %): con fichas de un solo
documento, las preguntas de los demás recibían una ficha ajena.
