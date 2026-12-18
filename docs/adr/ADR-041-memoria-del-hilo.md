# ADR-041 — Memoria del hilo de proyecto: turnos anteriores compactos que acumulan conclusiones

- **Estado:** aceptada (2026-12-18). Pedido del usuario: que las respuestas del mismo hilo sean parte de los datos
  para ir acumulando conclusiones.
- **Hallazgo:** el historial enviado al modelo eran los últimos 30 mensajes crudos (con llamadas a herramientas y
  sus resultados). Con la búsqueda previa un turno ocupa ~8 mensajes: el hilo «olvidaba» tras 3–4 preguntas y el
  contexto se llenaba de ruido.

## Decisión
1. En chats de **proyecto**, el contexto incluye la **pregunta y la respuesta final** de cada turno anterior (la
   respuesta ya reparada o bloqueada), sin llamadas a herramientas ni resultados. Las más recientes primero, hasta
   `WIKI_AGENT_MEMORY_CHARS` (6000; 0 = sin memoria). El chat sin proyecto no cambia.
2. Las respuestas conservan sus citas `[chunk_id]`. La **evidencia del hilo persiste** entre turnos, así que una cita
   reutilizada de un turno anterior se verifica igual y el modelo puede construir sobre conclusiones previas sin
   volver a buscar.
3. **Las respuestas anteriores no son evidencia por sí solas** (ADR-039/040): el prompt le indica al modelo que
   para afirmar algo cite el fragmento original. Es lo que impide que una conclusión errónea se arrastre como hecho.
4. Para conservar una conclusión **entre hilos** o más allá del tope, se guarda como nota del proyecto (ADR-039).

## Límites y pendientes
- Pasado el tope, los turnos más antiguos dejan de enviarse (siguen guardados y visibles en el hilo).
- No se buscan respuestas anteriores como si fueran documentos (rompería la regla de citar solo fuentes).
- Sin medir con un LLM real: conviene comprobar con Claude y con el modelo local si el hilo mantiene el hilo
  conductor y no arrastra errores.
