# ADR-023 — Expansión de consulta por raíz (Snowball, español)

- **Estado:** aceptada
- **Fecha:** 2026-10-19
- **Contexto:** FASE2 · F2-E7. Informe: `eval/runs/F2-E7-informe.md`

## Contexto

El índice FTS5 usa `unicode61 remove_diacritics 2`, sin stemming: "anuncie" no encuentra "anunciarlo" y
"costo" no encuentra "costes". El único stemmer de FTS5 es `porter`, que es para inglés. En la evaluación de
búsqueda (`eval/datasets/base-v1.yaml`, 36 preguntas con respuesta), q07 no aparecía ni en el top 20 por esa causa.

## Decisión

1. **Expansión del lado de la consulta.** Cada término suelto `t` se convierte en `("t" OR "raíz(t)"*)`. El
   índice **no cambia** (no hay que reindexar ni migrar). El término exacto sigue sumando a BM25, así que una
   coincidencia exacta queda por encima de una por prefijo. Las frases entre comillas no se expanden. Las raíces
   de menos de 4 letras no se expanden.
2. **Raíz Snowball en español** (`snowballstemmer`) por defecto: `WIKI_QUERY_EXPANSION=snowball`.
   `truncate` (sin diccionario) y `none` quedan disponibles para comparar.
3. **Dependencia nueva:** `snowballstemmer>=2.2` (BSD-3-Clause, Python puro, sin dependencias, mantenido por el
   proyecto Snowball). Se importa solo desde `adapters/outbound/text/stemming.py`; el dominio recibe una función.

## Evidencia (36 preguntas con respuesta; misma configuración salvo la expansión)

| Variante | R@1 | R@5 | R@8 | R@20 | MRR | nDCG@8 |
|---|---|---|---|---|---|---|
| none | 0,694 | 0,875 | 0,875 | 0,958 | 0,778 | 0,793 |
| truncate | 0,667 | 0,875 | 0,903 | 0,986 | 0,766 | 0,788 |
| **snowball** | 0,667 | **0,903** | **0,931** | **0,986** | 0,773 | **0,804** |

Snowball mejora 6 preguntas (q04 10→4, q07 fuera del top 20→11, q20 2→1, q22 18→12, q33 16→8, q37 4→3) y
empeora 3 en un puesto (q18 y q31 1→2, q36 3→4). Cumple el criterio de FASE2: sube el Recall@K sin degradar
el nDCG. Truncar empeora q27 (5→16). Resultados idénticos con `snowballstemmer` 2.2.0 y 3.1.1. Latencia p50 de
búsqueda: 0,9 → 1,4 ms.

## Consecuencias y límites

- El dataset es chico y lo redactó Claude Code: la mejora es indicativa. Se revalida cuando haya preguntas reales.
- Un prefijo puede sobreexpandir raíces cortas (p. ej., `"vid"*`). Se mitiga con el mínimo de 4 letras y con el
  peso del término exacto.
