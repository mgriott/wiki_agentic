# ADR-040 — Políticas (guardarraíles) visibles: reglas fijas, globales y por proyecto

- **Estado:** aceptada (2026-12-18).
- **Contexto:** las reglas «no inventes» y «cita solo lo recuperado» estaban fijas en `prompts.py` y en
  `verify_citations`, sin que se pudieran ver ni ampliar. El usuario pidió una sección visual de políticas, cargada
  de antemano con la regla de que el modelo **no invente ni busque fuera** y de que ayude solo a formular la consulta
  y a redactar la respuesta.

## Cómo funciona el RAG aquí (lo que las políticas protegen)
1. **Recuperar:** el LLM ayuda a convertir la pregunta en consultas; el *retrieval* (BM25+vectores+rerank) trae
   fragmentos de los documentos. El modelo **no es una fuente**.
2. **Aumentar:** solo esos fragmentos (más el tema/contexto/notas como orientación) entran al prompt.
3. **Generar:** el LLM redacta con esa evidencia y cita cada afirmación con su `chunk_id`.
4. **Verificar:** código determinista comprueba que cada `chunk_id` citado fue devuelto por una herramienta.

## Decisión
1. **Reglas fijas** (`domain/projects.FIXED_RULES`): solo lectura en la UI, con su explicación y *cómo se aplican*
   (código o prompt): solo la wiki; el modelo no es fuente; citas solo de lo recuperado; contexto y notas no se citan;
   solo los documentos del proyecto; clasificación (ADR-033); sin evidencia, no se responde.
2. **Políticas editables**, de dos alcances: **globales** (todos los chats de proyectos) y **del proyecto**. Cada una
   tiene título, texto (≤ 1000 car.) e interruptor. Van al prompt **después** de las reglas fijas y bajo el encabezado
   «no anulan las reglas anteriores»; son instrucciones de estilo o enfoque, no pueden desactivar una regla fija.
3. **Guardarraíl «bloquear sin citas válidas»** (`strict_citations`, global, **encendido por defecto**): si tras el
   intento de reparación la respuesta sigue citando algo no recuperado o no cita nada, se reemplaza por
   `EVIDENCIA INSUFICIENTE` + los fragmentos hallados, con aviso y evento de telemetría `guardrail.block`.
   Apagado, se entrega con aviso (comportamiento anterior).
4. El chat **sin proyecto** (CLI, MCP, eval, pestaña Chat) no cambia.

## Límites
- Las políticas editables son instrucciones al modelo (un modelo pequeño puede ignorarlas); la garantía dura está en
  las reglas aplicadas por código: alcance de documentos, verificación de citas y clasificación.
