# ADR-033 — Clasificación en el chat: nada confidencial llega a un LLM en la nube

- **Estado:** aceptada (aplica la recomendación del BRIEF Q1 y la opción (a) de ADR-027).
- **Fecha:** 2026-12-02
- **Contexto:** ADR-027 registró `access.classification` y dejó pendiente cómo aplicarla en el chat. El sistema
  debe aguantar cualquier contenido, no solo los documentos de ejemplo: el día que alguien configure un proveedor
  en la nube, un documento `confidential` no puede salir de la organización por esa vía.

## Decisión

1. **Regla:** si el proveedor del LLM es de la nube (`groq`, `anthropic`, `openai`, `azure_openai`), los
   documentos `confidential` y `restricted` son **invisibles para el chat**. Con `ollama` (servidor propio, local
   o remoto) o sin LLM, no cambia nada. Un proveedor desconocido se trata como nube (falla cerrado).
2. **Qué se oculta** (`QueryService.withheld`, solo en la instancia que usa el chat): búsqueda de fragmentos y
   de fichas (el filtro se aplica por `doc_ids`, también si el modelo pasa uno explícito), `read_passage`,
   `get_section`, `get_document`, `get_overview` (devuelven error por `doc_id`/`chunk_id`, así que adivinar un
   identificador no sirve), `get_related`, `list_documents` y el reconocimiento de nombres (ADR-032).
3. **Fichas (ADR-030):** también envían texto al LLM. Con proveedor en la nube, `wiki summarize` y el worker
   omiten esos documentos (`pending_summaries`) y `summarize` lo rechaza con un mensaje claro.
4. **No cambia** la CLI (`wiki search`, `wiki ask --no-llm`), el MCP ni la API: no pasan por el LLM de la nube.
   La instancia de consulta del chat se deriva con `dataclasses.replace(query, withheld=…)` en el contenedor.
5. Sin ajustes nuevos ni dependencias. La lista de proveedores en la nube está en `bootstrap/container.py`
   (`CLOUD_PROVIDERS`) y las clasificaciones en `domain/states.py` (`WITHHELD_FROM_CLOUD`).

## Alternativas descartadas

- **(b) Excluirlos de la búsqueda salvo que el usuario lo pida:** sin un modelo de usuarios no hay quién pida;
  el chat no distingue personas (BRIEF §multiusuario, futuro).
- **(c) Solo marcarlos en la respuesta:** el texto ya habría salido hacia el proveedor.

## Consecuencias y límites

- Es una barrera por proveedor, no un control de acceso por persona: el multiusuario sigue siendo futuro.
- Con un proveedor en la nube y un workspace donde todo es `confidential`, el chat responde "no hay documentos"
  (`EMPTY_ANSWER` se decide con `list_documents`). Es el comportamiento esperado.
- Un `openai` con `base_url` propio (p. ej. vLLM en un servidor interno) también se retiene, por seguridad. Si se
  necesita usarlo con documentos confidenciales, se usa el proveedor `ollama` (API compatible) o se añade un
  ajuste explícito en una ADR nueva.
- Pruebas: `tests/unit/test_withheld_classification.py`.
