# ADR-032 — Cobertura por documento nombrado en las preguntas que comparan

- **Estado:** aceptada.
- **Fecha:** 2026-12-02
- **Contexto:** F2-E6. `cross_doc` estaba en 0 % de evidencia entregada (q36: «¿Qué dicen El Rapto y El
  Quinto Sello sobre…?»). El ranking global se llenaba con un solo documento: la mejor evidencia de El
  Rapto quedaba en el puesto 13.

## Decisión

1. `domain/mentions.py` (puro) reconoce qué documentos nombra una pregunta. Cada documento tiene tres
   nombres posibles: título registrado, nombre del archivo original y **primera línea del texto** (el
   título impreso: «EL RAPTO» aunque el título registrado sea «Rapture»). Se normaliza sin acentos ni
   puntuación. Un nombre cuenta si aparece completo o, siendo largo, con 3 palabras seguidas
   («El Futuro Hogar Del Novio Celestial» nombra al documento de título más largo). «rapto» suelto no
   nombra «El Rapto».
2. `QueryService.search_knowledge` aplica la cobertura **solo si la consulta nombra 2 o más documentos**
   y no se pasó `doc_ids`: el mejor resultado de cada documento nombrado va primero (si el documento no
   tenía ninguno en el ranking, se hace una búsqueda acotada a él) y el resto sigue en su orden.
   **Solo añade**: con 0 o 1 documento nombrado el ranking no cambia. Vale para el prefetch, el agente,
   la CLI y `wiki eval --delivery`, sin tocar los nodos del grafo.
3. **Búsqueda previa del chat (añadido el mismo día):** si la pregunta nombra ≥2 documentos, el nodo `prefetch`
   lanza además una búsqueda acotada (`doc_ids`, 3 resultados) por cada uno y reparte las lecturas por turnos
   (`prefetch.balance`), para que el modelo vea evidencia de todos. `eval --delivery` hace lo mismo.
4. Sin ajustes nuevos ni dependencias. Costo: una búsqueda acotada extra por documento sin resultado
   (~1 s) solo en preguntas que comparan.

## Resultados (evidencia entregada, `wiki eval --delivery`, sin LLM)

| Dataset | antes | después |
|---|---|---|
| base-v1 | 0,838 (cross_doc 0,0) | **0,865** (cross_doc 1,0) |
| temas-v1 | 0,833 | 0,833 |
| parafrasis-v1 | 0,789 | 0,789 |
| entre-docs-v1 (5 preg. nuevas) | 0,60 | 0,60 |

## Respuestas (LLM del servidor remoto, `gemma4:26b`; `wiki eval --answers`)

| Conjunto | sin detección de nombres | con detección + búsqueda por documento |
|---|---|---|
| entre-docs-v1 (5 preg.) | 0 ok, 4 parciales, 1 fallida; cobertura 0,40 | 1 ok, 3 parciales, 1 fallida; cobertura 0,50 |
| propias-v1 u19, u20 (entre documentos) | fallan | **siguen fallando** (u19: no busca en el 2.º documento; u20: dice no haber información) |

La diferencia es **una pregunta** (x01) sobre n=5 con un LLM no determinista: mejora pequeña, no concluyente.
Los fallos que quedan son de síntesis (el modelo tiene el texto y responde incompleto) y de abstención
errónea. Es el caso que motivaría reabrir el chat v2 con orquestador/workers (F, ADR-034).

## Ampliación (mismo día): alcance con un solo documento y nombres cortos

Un caso real del usuario («cual es el orden de eventos luego del rapto ? en futuro hogar») mostró que la
respuesta se inclinaba a El Rapto aunque pidió «en futuro hogar». Causas y cambios:

1. **El alcance valía solo con ≥2 documentos.** Ahora vale con ≥1: ese documento va primero en la búsqueda, en
   la ficha entregada (`orientation` se acota a los nombrados, con respaldo sin acotar) y en las lecturas del
   prefetch. Sigue sin excluir nada.
2. **Nombres cortos:** 2 palabras bastan si abren un título largo (≥4 palabras): «futuro hogar» nombra «El Futuro
   Hogar Del Novio Celestial Y La Novia Terrenal»; «la novia» (mitad del título) y «luego del rapto» (sin «el»)
   no nombran nada.
3. **Guarda contra falsos positivos** (la encontró una prueba existente): la primera línea del texto solo cuenta
   como nombre si parece un título (≤12 palabras y sin punto/coma/dos puntos final). Sin ella, «¿Cuál fue la
   facturación?» «nombraba» al Informe anual porque su primera línea es una oración.
4. **Títulos repetidos** (`domain.markdown.clean_title`): Docling unió tres líneas del título en un encabezado.
   El **índice conserva el título original** (limpiarlo movió el ranking de fichas: parafrasis-v1 ficha correcta
   .63 → .47); la limpieza se usa para reconocer nombres y para MOSTRAR (resultados, fuentes, listados, API).

Medición (entrega, sin LLM): sin regresiones (base-v1 .865, temas-v1 1.0, parafrasis-v1 .789, entre-docs-v1
.80); `u22`/`u23` (preguntas reales del usuario) pasan a recibir la ficha y los pasajes del documento
correcto. Un intento previo que limpiaba el título guardado subió base-v1 a .892 por azar (q44) y bajó otras
dos medidas: se descartó.

**Respuestas, u22 (una corrida cada uno, no concluyente):** el código viejo mezclaba El Rapto con El Futuro
Hogar y el juez le dio cobertura 1,0; el nuevo respondió solo con El Futuro Hogar (más preciso en fuente, y
añadió la Cena de las Bodas) pero omitió la persecución/el grupito como Enoc → cobertura 0,5. La recuperación
es correcta (c0118 es el 1.º del documento); la omisión fue de síntesis del modelo. Los `answer_points` de u22
no incluyen la Cena de las Bodas, así que el dataset favorece la respuesta antigua.

**A/B híbrido frente a BM25 en respuestas** (`gemma4:26b`, 1 corrida): parafrasis-v1 15/19 ok frente a 12/19;
cita de la evidencia correcta 79 % frente a 68 %; temas-v1 4/6 frente a 2/6, cita correcta 100 % frente a 67 %,
citas sin respaldo 10 % frente a 18 %. La búsqueda híbrida sí mejora el acierto en preguntas difíciles de
recuperar; en `propias-v1` (fáciles) da lo mismo (18/21 ambas).

## Lectura honesta

- La mejora es **una pregunta** (q36). En `entre-docs-v1` (5 preguntas escritas por la misma sesión que
  diseñó la función) es neutra: dentro de cada documento la evidencia queda en los puestos 3 a 12 o fuera
  del top 20, así que garantizar «un pasaje por documento» no basta para acertar el pasaje. El límite es el
  ranking dentro del documento para preguntas compuestas, no la cobertura.
- **Probado y descartado:** buscar dentro de cada documento SIN las palabras de su nombre. Empeoró x02
  (0,5 → 0,0) y no mejoró nada.
- **`numeric_table` (q03): sin cambio, a propósito.** La evidencia está en el puesto 5 del documento
  correcto («¿cómo se dividía la noche?» frente a «vigilias»: brecha semántica, no de chunking). Se midieron
  cuatro políticas de lectura del prefetch en los tres datasets; la mejor (3 lecturas en vez de 2) gana
  1 pregunta en base-v1 y nada en los otros dos, con ~32 % más de texto para un modelo de contexto chico.
  No se adopta. Lo mismo vale para q07, q18, q27 y q44: casi aciertos en los puestos 3 a 8 donde el
  cross-encoder duda.
- Falta medir si el modelo **acierta** (`wiki eval --answers`): estas cifras miden que llegue el pasaje.

## Consecuencias

- `entre-docs-v1.yaml` queda como prueba de que la función hace lo que dice; no como medida independiente.
- Pendiente: las preguntas propias del usuario (`eval/datasets/propias-v1.yaml`) para medir sin sesgo.
