# ADR-031 — Búsqueda híbrida: semántica por ventanas (e5-small ONNX) + BM25 con fusión RRF

- **Estado:** aceptada. Activa en el `.env` del proyecto (`WIKI_SEARCH_MODE=hybrid`); el valor por defecto del
  código sigue siendo `bm25`.
- **Fecha:** 2026-12-02
- **Contexto:** FASE2 F2-E8. El usuario pidió probar la búsqueda semántica primero porque la app "no es
  certera". ADR-006 dejaba los vectores para después de evaluar.

## Decisión

1. **Embeddings en CPU con ONNX**, sin dependencias nuevas (`onnxruntime`, `tokenizers` y `huggingface-hub`
   ya vienen con el extra `rerank`). Modelo `Xenova/multilingual-e5-small` (384 dimensiones, español),
   archivo `onnx/model_quantized.onnx` (int8, ~120 MB). El ONNX int8 del repositorio oficial exige AVX-512 y
   este equipo solo tiene AVX2.
2. **Se vectorizan ventanas, no el fragmento entero** (`WIKI_EMBED_WINDOW_CHARS=600`). Un fragmento de
   ~1 800 caracteres diluye la idea en un solo vector. `domain/windows.py` parte cada fragmento en ventanas
   de oraciones de ~600 caracteres con una oración compartida; la búsqueda toma la mejor ventana de cada
   fragmento (*small-to-big*). **El fragmento sigue siendo la unidad que se cita**: chunking, `char_start`,
   `char_end`, páginas y hashes no cambian. El snippet de un resultado solo semántico es la ventana que
   coincidió.
3. **Vectores derivados y reconstruibles**: tabla `chunk_vectors` en el índice (migraciones 4 y 5), clave
   `(chunk_id, window)`. Se calculan antes de abrir la transacción de publicación y se insertan dentro de ella
   (ADR-012). Si el embedder falla, el documento se publica sin vectores y `wiki reindex` los completa. La
   etiqueta guardada es `modelo|w<ventana>`: si cambia el modelo o la ventana, los vectores viejos dejan de
   contar. Fuerza bruta con numpy: con cientos de fragmentos no hace falta `sqlite-vec`.
4. **Decorador `HybridSearchIndex`** (aplicación), solo en el camino de consulta y por debajo del rerank:
   `semántica top-N + BM25 top-N → RRF → cross-encoder → top_k`. Si falla el embedder o no hay vectores, se
   devuelve el orden BM25. Puertos nuevos: `Embedder` y `VectorSearch`.
5. **Ajustes:** `WIKI_SEARCH_MODE=bm25|hybrid`, `WIKI_EMBED_MODEL`, `WIKI_EMBED_ONNX_FILE`,
   `WIKI_EMBED_WINDOW_CHARS=600`, `WIKI_HYBRID_CANDIDATES=20`, `WIKI_RRF_K=60` y
   `WIKI_HYBRID_WEIGHTS=[1.0,1.0]` (semántica, BM25; JSON).

## Criterio fijado antes de medir

Adoptar `hybrid` si, frente a BM25 + rerank con 20 candidatos: R@8 de base-v1 no baja más de 0,01; mejora al
menos 0,03 el MRR o R@8 de temas-v1, o sube la evidencia entregada; y la latencia no empeora de forma
importante.

## Resultados

Tres datasets: `base-v1` (37 preguntas, con el vocabulario del texto), `temas-v1` (6, "¿qué es X?") y
`parafrasis-v1` (19, nuevo: preguntas que no copian las palabras del pasaje; las escribí yo después de
muestrear pasajes al azar, con citas verificadas contra el corpus). Corridas en `eval/runs/20261202T*`.

### Primera ronda: un vector por fragmento entero

| Configuración | base R@8 | base entrega | temas R@8 | temas entrega | paráfrasis R@8 | paráfrasis entrega |
|---|---|---|---|---|---|---|
| A BM25 + rerank 20 (actual) | 0,987 | 0,865 | 0,361 | 0,833 | 0,737 | 0,684 |
| B híbrido 1:1 + rerank | 0,959 | 0,838 | 0,333 | 0,833 | 0,789 | 0,684 |
| C híbrido sin rerank | 0,905 | 0,946 | 0,222 | 0,167 | 0,737 | 0,526 |

**No se cumplía el criterio:** B perdía 0,027 de R@8 en base-v1 y no mejoraba temas-v1. También se probaron
solo semántica + rerank, pesos 0,5:1 (idéntico a A) y 2:1 (peor), y rerank sobre 40 candidatos (sube temas-v1
pero baja base-v1 y duplica la latencia): ninguno fue una mejora limpia.

**Diagnóstico:** el vector del fragmento entero diluye la idea. Con solo la semántica (sin BM25 ni rerank), en
`parafrasis-v1`, la mejor posición de la evidencia mejoraba al partir en ventanas:

| Vectorización | R@8 | R@20 | MRR |
|---|---|---|---|
| fragmento entero | 0,63 | 0,74 | 0,42 |
| ventana 600 | **0,74** | **0,89** | **0,48** |
| ventana 350 | 0,58 | 0,79 | 0,36 |

### Segunda ronda: ventanas de 600 caracteres

| Configuración | base R@8 / MRR | base entrega | temas R@8 / MRR | temas entrega | paráfrasis R@8 / MRR | paráfrasis entrega |
|---|---|---|---|---|---|---|
| A BM25 + rerank 20 | 0,987 / 0,857 | 0,865 | 0,361 / 0,357 | 0,833 | 0,737 / 0,695 | 0,684 |
| **B híbrido 1:1 + rerank** | **0,987** / 0,846 | 0,838 | **0,556 / 0,485** | 0,833 | **0,842 / 0,771** | **0,789** |
| C híbrido sin rerank | 0,905 / 0,801 | 0,811 | 0,361 / 0,415 | 0,333 | 0,789 / 0,554 | 0,632 |
| D híbrido 2:1 + rerank | 0,905 / 0,813 | 0,811 | 0,528 / 0,589 | 0,833 | 0,842 / 0,735 | 0,737 |

- **B cumple el criterio:** R@8 de base-v1 igual (0,987); temas-v1 sube R@8 +0,19, R@20 de 0,50 a 0,81 y
  MRR +0,13. En paráfrasis gana p01 y p18 sin perder ninguna.
- **Costo:** la latencia de búsqueda (p95) sube de ~1,8 s a ~2,2 s; reindexar 314 fragmentos (828 ventanas)
  tarda ~31 s.
- **Pérdida conocida:** en la entrega de base-v1 B pierde q44 ("quienes le dijeron : en eso estamos confiando
  hno branham ?", una pregunta coloquial con errores de tipeo): la evidencia queda fuera de los 6 pasajes
  entregados. No gana ninguna en base-v1.
- Los pesos 2:1 (semántica primero) no superan a 1:1 en general: base-v1 baja a R@8 0,905 (por debajo del límite); solo mejoran el MRR de temas-v1 (0,589 frente a 0,485).

## Lectura honesta

- **Corrección de una frase anterior de este ADR:** la primera versión decía que el híbrido sin rerank
  "resuelve `cross_doc` y `numeric_table`". `cross_doc` tiene **una** pregunta (q36) y `numeric_table` dos
  (q03, q09): no es una tendencia. Con ventanas, `cross_doc` sigue sin resolverse con rerank.
- **Sesgo de `parafrasis-v1`:** son 19 preguntas escritas por la misma sesión que eligió las ventanas de 600
  (se probaron tres tamaños con ese mismo dataset), así que sus cifras favorecen a la configuración elegida.
  La evidencia independiente es la de `temas-v1` y `base-v1`, que no se usaron para elegir la ventana.
- Una pregunta mueve 0,053 en paráfrasis, 0,167 en temas y 0,027 en base: las diferencias pequeñas no son
  concluyentes. Falta un dataset más grande y con preguntas entre documentos.
- Las latencias son del equipo con poca memoria libre; no son comparables con las de ADR-028.

## Consecuencias

- La ingesta y `wiki reindex` calculan vectores. Cambiar de modelo o de tamaño de ventana exige `wiki reindex`;
  `missing_vectors` cuenta los fragmentos sin vector vigente.
- El índice guarda ~1,5 KB por ventana (~2,6 ventanas por fragmento).
- Para volver al comportamiento anterior: quitar `WIKI_SEARCH_MODE=hybrid` del `.env`.
- **Pendiente:** ampliar los datasets (preguntas entre documentos y más paráfrasis, escritas por una persona);
  medir `wiki eval --answers` con un LLM local cuando haya memoria; revisar q44 (preguntas con errores de
  tipeo).
