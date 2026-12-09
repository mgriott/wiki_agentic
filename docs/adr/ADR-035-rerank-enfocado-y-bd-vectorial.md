# ADR-035 — Rerank sobre ventana enfocada (rechazado) y base de datos vectorial (no hace falta)

- **Estado:** aceptada. Registra dos decisiones tomadas con medición el 2026-12-08.
- **Fecha:** 2026-12-08
- **Contexto:** el usuario pidió revisar si convenía mejorar el indexado o la ingesta y si valía la pena una
  base de datos vectorial. Se midió el índice real (4 documentos, 314 fragmentos, 828 vectores de ventana).

## Decisión

1. **No se adopta una base de datos vectorial.** La búsqueda semántica es fuerza bruta con numpy sobre la
   tabla `chunk_vectors` y cuesta ~8 ms con 828 vectores (crece lineal: ~1 s hacia 100 000 vectores). Una BD
   externa (Qdrant, Chroma…) agregaría un servicio y una copia de los datos que sincronizar, y rompería
   «publicar una versión = una transacción» (ADR-012). **Umbral para reabrir:** más de 50 000 vectores o
   búsqueda vectorial por encima de 150 ms. Primer paso entonces: matriz en memoria con invalidación al
   publicar; segundo: `sqlite-vec` (mismo archivo SQLite, sigue transaccional). No un servicio aparte.
2. **Rerank sobre ventana enfocada (H1): rechazado, código apagado.** Hallazgo: el cross-encoder trunca a
   256 tokens y el 88 % de los fragmentos es más largo, así que no ve la segunda mitad. H1 le pasa título +
   encabezados + la ventana que mejor coincide con la pregunta (`WIKI_RERANK_WINDOW_CHARS`, 700). Resultado
   frente a la línea base H0: base-v1 MRR .846→.882, pero temas-v1 .485→.345 y parafrasis-v1 .771→.659. El
   criterio fijado antes de medir exigía que ningún dataset bajara más de 0,02 de MRR: **no se cumple**. Queda
   en el código con valor 0 (apagado). Subir el límite a 512 tokens ya estaba descartado (ADR-028: 2,3× el
   costo sin ganar). Variante pendiente, solo si H2 no alcanza: título + ~300 caracteres iniciales + mejor
   ventana.
3. **Embedder `nomic-embed-text` (servidor, 768 dim.): rechazado.** temas-v1 MRR .361, R@8 .417, peor que
   `multilingual-e5-small`. El adaptador `OllamaEmbedder` queda como opción (`WIKI_EMBED_PROVIDER=ollama`),
   sin uso por defecto. Si se prueba otro embedder, que sea multilingüe (p. ej. `bge-m3`), pidiendo permiso
   antes de descargar modelos al servidor.
4. **Ingesta (H3):** vencer el plazo de sondeo de Docling ya no es un error transitorio: no se reenvía el PDF
   mientras la tarea anterior sigue corriendo. El mensaje indica subir `WIKI_DOCLING_TIMEOUT_S`.
5. **Diagnóstico (H4):** `wiki doctor` informa cuántos fragmentos no tienen vectores y pide `wiki reindex`.

## Alternativas descartadas
- Trocear desde el JSON de Docling en vez del Markdown: reescritura grande sin un fallo medido.
- Fragmentos de 3000 caracteres o solapamiento: H1 atacaba el mismo síntoma sin cambiar la unidad de cita.
- Tablas partidas por salto de página: sospecha sin verificar; reabrir al ingerir documentos con tablas largas.

## Limitaciones
Los datasets los escribió Claude y el corpus tiene 4 documentos: las diferencias pequeñas pueden ser ruido.
La única medida sin sesgo son las preguntas del usuario en `eval/datasets/propias-v1.yaml`.
