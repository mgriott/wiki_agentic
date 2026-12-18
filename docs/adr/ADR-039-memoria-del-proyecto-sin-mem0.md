# ADR-039 — Memoria del proyecto: notas propias; mem0 evaluado y descartado por ahora

- **Estado:** aceptada (2026-12-18).
- **Contexto:** el usuario quiere mantener historial/memoria por proyecto y pidió evaluar mem0 y decir si aporta
  respecto del *retrieval*.

## Hechos (confirmados con fuentes públicas, a 2026-12)
- mem0 extrae «recuerdos» con un **LLM** al llamar `add()` (una llamada extra por mensaje) y los guarda en un almacén
  vectorial; su pila autoalojada oficial usa PostgreSQL+pgvector y Neo4j, no SQLite. Con modelos locales funciona vía
  Ollama + Qdrant, pero la ruta es de la comunidad.
- Envía telemetría de uso a PostHog salvo que se apague (`MEM0_TELEMETRY=false` antes de importar).
- Los números de rendimiento publicados son de su plataforma gestionada, no de la versión abierta.

## Evaluación frente a esta app
- **Recuperación (RAG):** no mejora nada. mem0 recuerda *lo dicho en la conversación*, no el contenido de los
  documentos. La búsqueda (BM25+vectores+rerank, ADR-028/031) y su evaluación (`wiki eval`) no cambian.
- **Contradice un principio del dominio:** los recuerdos son texto generado por un LLM y **no se pueden citar**
  (sin `chunk_id`, versión, página ni hash). Inyectarlos como hechos rompe «no inventar»; inyectarlos como pista
  exige que no se citen, que es justo lo que ya hace una nota de proyecto.
- **Costo:** una llamada de LLM por mensaje (lenta con el modelo local; gasto con Claude), una dependencia pesada y
  otro almacén que respaldar; con Claude, además, envía a la nube el texto de la conversación.
- **Ya cubierto:** el hilo completo se guarda (ADR-038) y el modelo recibe los últimos mensajes del hilo.

## Decisión
1. **Memoria propia = notas del proyecto**, visibles, editables y borrables. Las crea el usuario o con «Guardar como
   nota» sobre una respuesta (el usuario aprueba el texto). Se inyectan en el prompt como **orientación**, nunca como
   evidencia ni como fuente citable, con un tope de caracteres.
2. **mem0 queda descartado por ahora.** Detrás de `ProjectStore.list_notes` hay un único punto por el que una memoria
   automática podría entrar más adelante.
3. **Criterio para reabrir:** hilos largos donde el modelo pierda el contexto o preguntas repetidas del usuario sobre
   preferencias; se mediría con respuestas reales (`wiki eval --answers`) con y sin memoria, con telemetría apagada y
   modelos locales, y con las notas marcadas como no citables.
