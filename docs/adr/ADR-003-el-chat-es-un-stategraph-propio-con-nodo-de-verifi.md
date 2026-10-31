# ADR-003 — El chat es un StateGraph propio con nodo de verificación de citas

- **Estado:** aceptada (brief §7)
- **Fecha:** 2026-10-15

## Decisión

El chat es un **`StateGraph` propio** con nodo de verificación de citas. `create_agent` se permite solo para un *spike* comparativo.

## Motivo

Control explícito del ciclo, de los límites y de la verificación determinista de citas; testeable nodo a nodo.

## Alternativa descartada

Agente prefabricado sin verificación.
