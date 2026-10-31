# ADR-029 — Preguntas sobre el tema central de un documento: dataset temas-v1 y respaldo por empate BM25

- **Estado:** aceptada (solución parcial; la de fondo queda propuesta)
- **Fecha:** 2026-10-28
- **Contexto:** prueba del usuario: "¿qué es el quinto sello?" no devolvía nada útil.

## Problema medido

Las preguntas del tipo "¿qué es X?", cuando X es el título del documento, dejan a BM25 sin términos que
distingan un fragmento de otro:

- Se quitan las palabras vacías y queda "quinto sello", que está en el título de los 104 fragmentos.
- Los 50 primeros resultados tienen el mismo puntaje (0,000) y el orden es arbitrario.
- El rerank (ADR-028) no lo corrige. Un cross-encoder que compara "qué es el quinto sello" con fragmentos
  que hablan todos del Quinto Sello no distingue cuál lo *explica*.

base-v1 no tenía preguntas de este tipo, así que sus métricas no lo mostraban.

## Decisión

1. **Dataset nuevo `eval/datasets/temas-v1.yaml`** con 6 preguntas de tipo `document_topic`. Se mide aparte
   para no romper la serie comparable de base-v1.
2. **Respaldo en `Fts5SearchIndex.search`:** si todos los candidatos empatan, se repite la búsqueda con
   peso 0 para el título y los encabezados, es decir, puntuando solo el contenido. Con cualquier diferencia de
   puntaje se mantienen los pesos de F2-E7.

## Evidencia (MRR)

| | BM25 | BM25 + rerank |
|---|---|---|
| temas-v1 antes | 0,278 | 0,227 |
| temas-v1 con el respaldo | 0,333 | 0,352 |
| base-v1 (sin cambios) | 0,779 | 0,852 |

- La pregunta del usuario ("¿qué es el quinto sello?", t01) pasa de no aparecer entre los 20 primeros a la
  6.ª posición, y a la 4.ª con rerank.
- t03 ("Explícame el quinto sello") queda en la 2.ª con rerank.
- t02 ("¿De qué trata el sermón El Quinto Sello?") sigue sin aparecer.
- Prototipos descartados:
  - Reordenar todos los fragmentos del documento con el cross-encoder: MRR 0,39 y 5 s por pregunta.
  - Puntuar siempre solo el contenido: no se adopta sin medirlo en base-v1.

## Consecuencias y propuesta (pendiente)

El respaldo saca estas preguntas del "ruido", pero no basta: la búsqueda previa del chat solo lee los 2
primeros resultados, y la explicación de un tema central está repartida por todo el documento.

La solución propuesta es un **resumen por documento** generado al ingerir:
- Un fragmento más, con citas a los fragmentos de los que sale.
- Se marca como generado: no es texto del original.
- Que `get_document` y la búsqueda previa lo consulten primero cuando la pregunta apunta al tema de un
  documento.

Requiere un LLM en la ingesta y aprobación, porque introduce texto que no está en el original.
