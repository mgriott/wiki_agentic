# ADR-028 — Rerank de la búsqueda con un cross-encoder multilingüe ONNX

- **Estado:** aceptada
- **Fecha:** 2026-10-27
- **Contexto:** FASE2 F2-E10 (rerank como experimento separado) y guía §11, experimento 4.

## Problema medido

BM25 casi siempre recupera el fragmento correcto, pero no siempre lo pone primero:

- **Métricas:** R@20 = 0,987, mientras que R@1 = 0,676 y MRR = 0,779.
- **Posición del primer fragmento relevante** en 37 preguntas: la 1.ª en 25, entre la 2.ª y la 8.ª en 10, y
  entre la 9.ª y la 20.ª en 2.

La búsqueda previa del chat (ADR-025) solo lee los 2 primeros resultados.

## Decisión

1. **Decorador `RerankingSearchIndex`** (aplicación) sobre el puerto `SearchIndex`.
   - BM25 propone candidatos. El cross-encoder reordena los `WIKI_RERANK_CANDIDATES` primeros usando el texto
     íntegro: título, encabezados y contenido. El resto sigue en orden BM25.
   - Si el modelo falla, se usa el orden BM25. El evento `retrieval.rerank` registra el error y
     `fallback=bm25`.
   - **Solo en el camino de consulta:** chat, búsqueda previa, MCP, `wiki search` y `wiki eval`.
   - La ingesta, la publicación y las relaciones léxicas usan el índice sin rerank.
2. **Modelo:** `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`.
   - Licencia Apache-2.0 y unos 118 M de parámetros.
   - Entrenado con mMARCO, que incluye español e inglés.
   - Se usa el ONNX cuantizado `onnx/model_quint8_avx2.onnx` (119 MB).
3. **Descartados:**
   - `jina-reranker-v2-base-multilingual`: licencia **CC-BY-NC-4.0**, no comercial.
   - `BAAI/bge-reranker-v2-m3`: Apache-2.0, pero 568 M de parámetros y unos 2,3 GB en ONNX fp32. Solo se
     probaría si el modelo pequeño no alcanzara.
4. **Ejecución:** `onnxruntime` y `tokenizers` en CPU, **sin PyTorch**, que pesaría varios GB y la memoria ya
   escasea con Ollama.
   - Extra opcional `rerank`, que agrega `onnxruntime`, `tokenizers` y `huggingface-hub` (y trae `numpy`).
   - El modelo se lee del caché de Hugging Face sin red; si falta, se descarga una vez.
   - La aplicación y el dominio tienen prohibido importar estas librerías (import-linter).
5. **Configuración:**
   - Valores por defecto: `WIKI_RERANK_CANDIDATES=10` y `WIKI_RERANK_MAX_LENGTH=256` tokens por par.
   - `WIKI_RERANK=onnx` va en `.env.example`. En el código el valor por defecto sigue siendo `none`, porque el
     extra es opcional.

## Evidencia

Dataset base-v1, 37 preguntas con respuesta; CPU de 12 núcleos con AVX2.

| Configuración | R@1 | R@3 | R@8 | nDCG@8 | MRR | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|
| BM25 (sin rerank) | 0,676 | 0,838 | 0,932 | 0,809 | 0,779 | 3 | 5 |
| 20 cand., 512 tok. | 0,784 | 0,865 | 0,946 | 0,862 | 0,840 | 3107 | 3292 |
| 20 cand., 384 tok. | 0,757 | 0,919 | 0,960 | 0,866 | 0,845 | 2152 | 2749 |
| 20 cand., 256 tok. | 0,784 | 0,919 | **0,987** | **0,882** | **0,858** | 1335 | 1676 |
| 20 cand., 192 tok. | 0,757 | 0,892 | 0,960 | 0,862 | 0,844 | — | 1199 |
| 20 cand., 128 tok. | 0,784 | 0,865 | 0,946 | 0,841 | 0,840 | — | 758 |
| 10 cand., 384 tok. | 0,784 | 0,892 | 0,932 | 0,855 | 0,843 | 1106 | 1203 |
| **10 cand., 256 tok. (por defecto)** | **0,784** | **0,932** | 0,932 | 0,859 | 0,852 | **674** | **852** |

Corrida por defecto: `eval/runs/20261027T222011Z-rerank-adr028`. Las demás están en `eval/runs/*-rerank-*`.

**Por pregunta, con la configuración por defecto frente a BM25:**
- Mejoran 9 preguntas, por ejemplo q33 de la 8.ª posición a la 1.ª, q04 de la 4.ª a la 2.ª y q27 de la 5.ª
  a la 3.ª.
- Empeoran 2: q03 pasa de la 1.ª a la 3.ª y q18 de la 2.ª a la 3.ª.
- Preguntas con la evidencia en los 2 primeros resultados: de 30 a 31.

**Criterio fijado antes de medir:**
- MRR +0,03 o más, o R@3 +0,05 o más: se cumple, con MRR +0,072 y R@3 +0,095.
- Que no más de 2 preguntas pierdan el primer puesto: se cumple, con 1.
- Latencia p95 menor que 1 s: se cumple, con 0,85 s.

## Consecuencias

- Cada búsqueda cuesta unos 0,7 s más en CPU. Frente a una respuesta del LLM local (2–4 min) es despreciable;
  en `wiki search` y en MCP se nota.
- Con 20 candidatos, R@8 sube a 0,987 a cambio del doble de latencia. Conviene cuando el LLM es el cuello de
  botella.
- El primer arranque descarga unos 120 MB. `wiki doctor` (con `WIKI_RERANK=onnx`) verifica el modelo.
- **Pendiente:** medir el efecto en las respuestas con `wiki eval --answers`, con y sin rerank, cuando haya un
  LLM disponible.
