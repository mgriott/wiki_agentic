# ADR-002 — LangGraph para ambos grafos (ingesta y chat)

- **Estado:** aceptada (brief §7)
- **Fecha:** 2026-10-15

## Decisión

**LangGraph para ambos grafos** (ingesta y chat). *Sustituye* la indicación de la guía original de "no usar LangGraph al principio".

## Motivo

La ingesta necesita **pausa humana persistente** (`interrupt`) para revisión, **reanudación tras caídas** (checkpointer) y **streaming de progreso**; el chat necesita un ciclo de herramientas con límites y verificación. Implementarlo a mano sería reconstruir LangGraph.

## Alternativa descartada

Máquina de estados propia; Temporal (excesivo para el MVP).
