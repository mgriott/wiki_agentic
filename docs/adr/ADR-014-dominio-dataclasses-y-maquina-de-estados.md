# ADR-014 — Dominio con dataclasses y máquina de estados ampliada

- **Estado:** aceptada
- **Fecha:** 2026-10-15

## Decisión

1. Las entidades del dominio son `dataclasses(frozen=True, slots=True)` + `StrEnum`; el dominio no
   importa pydantic (resuelve el ❓ de §9.2). Los DTO de la API y la configuración sí usan pydantic.
2. La tabla de transiciones de `JobState` amplía el diagrama de §10.2 con transiciones que el
   propio brief describe en texto pero no dibuja:
   - `VALIDATED → QUARANTINED`: `commit_corpus` revalida el YAML y puede fallar (§11.3/§11.4).
   - `CHUNKED | INDEXED → FAILED`: error de indexación reintentable (nodo `index`).
   - `EXTRACTED | NORMALIZED | VALIDATED → FAILED`: errores inesperados (E/S, bugs) en nodos;
     el runner marca `FAILED` cualquier excepción no recuperada.
   - `FAILED → RECEIVED`: reintento manual (`POST /jobs/{id}/retry`), incrementa `attempts`.
3. `ValidationDecision` tiene tres valores (`pass`, `review`, `quarantine`). El `fail` de
   `IngestionState.decision` (§11.2) no tenía ruta propia en §11.4; un control obligatorio que
   falla va a cuarentena (§11.5).
4. No se añade un estado para `commit_corpus`: el trabajo sigue en `VALIDATED` hasta `CHUNKED`.

## Motivo

Pureza y testeabilidad del dominio; las transiciones extra eran necesarias para que el grafo de
§11.4 pudiera registrar cada salida sin violar la máquina de estados.
