# ADR-015 — Puertos síncronos/asíncronos y checkpointer async

- **Estado:** aceptada
- **Fecha:** 2026-10-15

## Decisión

- Son **asíncronos** los puertos de red o espera: `DocumentConverter` (Docling), `EventPublisher`.
- Son **síncronos** los de almacenamiento local: SQLite (un único escritor, consultas de ms),
  sistema de archivos y extractores de referencia (`pdftotext` vía subprocess). Los nodos async
  del grafo los llaman con `asyncio.to_thread` cuando el coste lo justifique.
- Como FastAPI y el worker corren en un event loop, el checkpointer de LangGraph será
  `AsyncSqliteSaver` (`langgraph.checkpoint.sqlite.aio`, mismo paquete) en lugar de `SqliteSaver`
  (que el brief menciona en §6.3). Se inyecta desde `bootstrap`.

## Alternativa descartada

Todo async con `aiosqlite` en los repositorios: más complejidad sin beneficio con un único escritor.
