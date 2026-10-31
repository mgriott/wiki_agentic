# ADR-025 — Búsqueda previa del chat (prefetch) y abstención no literal

- **Estado:** aceptada
- **Fecha:** 2026-10-19
- **Contexto:** FASE2 · F2-E6 (primer paso del chat v2), medido con F2-E5b

## Problema medido

Con el modelo local `qwen3-4b-8k` (Qwen3-4B-Instruct-2507, CPU), el agente **no llamaba a ninguna herramienta**:
respondía "EVIDENCIA INSUFICIENTE" sin buscar (0 herramientas en 11/11 preguntas). Ollama ignora
`tool_choice: required`. Por eso `wiki search` encontraba la evidencia y el chat no: el chat dependía de que el
modelo decidiera buscar.

## Decisión

1. **Búsqueda previa determinista** (`WIKI_AGENT_PREFETCH=true`, por defecto): antes de la primera llamada al
   LLM, el grafo ejecuta `search_knowledge` con la **pregunta literal** (la misma búsqueda que `wiki search`)
   y `read_passage` (fragmento + 1 siguiente) sobre los `WIKI_AGENT_PREFETCH_READ` (2) primeros resultados. Se
   registran como llamadas a herramientas normales: evidencia, trazas y verificación de citas iguales; el
   modelo puede seguir buscando.
2. **Regla 4 del prompt:** responder si un fragmento contiene la respuesta aunque use otras palabras; los
   vocativos de la pregunta ("hno. Branham") no son parte de lo que hay que encontrar; abstenerse solo si
   ningún fragmento la contiene.

## Evidencia (semilla T1, 11 preguntas, mismo modelo, juez = mismo modelo)

| | Sin búsqueda previa | Con búsqueda previa |
|---|---|---|
| Resultado | 1 ok (abstención), 10 fallo A | **9 ok**, 1 parcial (C), 1 fallo (B) |
| `gold_cited_rate` | 0,0 | **0,9** |
| Cobertura de `answer_points` | 0,00 | **0,80** |
| Citas sin respaldo | — | 0 % |
| Falsas abstenciones | 100 % | **0 %** |
| Herramientas por pregunta | 0 | 2,9 |
| Tokens de entrada por pregunta | 393 | 2460 |

Corridas: `eval/runs/20261019T174641Z-answers-t1-qwen3-4b-instruct` y `…T175857Z-answers-t1-qwen3-4b-prefetch`
(esta última con la regla 4 anterior). Pregunta real del usuario (q44, "en eso estamos confiando"): sin búsqueda
previa, abstención sin buscar; con búsqueda previa y la regla 4 nueva, cita `DOC-000003@v1#c0085` (pág. 47,
"millones gritaron a una sola voz"), aunque con reservas.

## Consecuencias

- +2000 tokens de entrada por pregunta: entra en la ventana de 8192 y en el límite de Groq (8000/min).
- En CPU, ~2–4 min por pregunta con el modelo de 4B (más con el juez).
- El juez es el mismo modelo de 4B: la cobertura es indicativa. Revalidar con Groq cuando haya cuota.
