# ADR-038 — Proyectos, hilos y notas viven en SQLite (`projects.sqlite`)

- **Estado:** aceptada (2026-12-18). Decisión del plan aprobado por el usuario.
- **Contexto:** se pide poder crear **proyectos** (nombre, tema, contexto y documentos elegidos), abrir un chat dentro
  de cada uno y **guardar los hilos**. Hasta ahora los hilos viven solo en el checkpointer de LangGraph
  (`checkpoints.sqlite`) y se podan a los 30 días (ADR-019). El usuario preguntó si hace falta Postgres.

## Decisión

1. **SQLite**, en `data/db/projects.sqlite`, con el mismo `Database` (WAL, migraciones por `user_version`) que ya usan
   el registro, el índice y la telemetría. Tablas: `projects`, `project_documents`, `policies`, `project_notes`,
   `threads`, `thread_turns` y `settings`.
2. **Por qué no Postgres:** un solo usuario y un solo escritor; ya hay cuatro bases SQLite con migraciones y copias de
   seguridad por archivo; Postgres sería otro servidor que instalar, respaldar y asegurar sin ninguna ganancia hoy.
   Se reabre si aparece multiusuario concurrente, despliegue remoto o >1 instancia de la app.
3. **Estado canónico, no derivado:** `wiki reindex` no lo toca (a diferencia del índice).
4. **El checkpointer sigue siendo el estado del grafo**; `thread_turns` guarda el resultado visible de cada turno
   (pregunta, respuesta, citas ya resueltas y avisos) para reabrir un hilo con sus citas clicables sin depender de la
   retención del checkpointer. Los hilos de proyectos **no se podan**; los hilos sin proyecto, sí (ADR-019).
5. Borrar un proyecto borra en cascada sus políticas, notas, hilos y turnos, y el estado de sus hilos en el checkpointer.

## Consecuencias
- Un proyecto referencia documentos por `doc_id` (sin clave foránea: viven en otra base). Si un documento se retira,
  el chat simplemente deja de verlo (el alcance es una intersección con lo publicado).
- Respaldo: copiar `data/db/projects.sqlite` junto con las demás bases.
