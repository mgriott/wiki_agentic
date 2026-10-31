# ADR-016 — Proveedor LLM gratuito: Groq

- **Estado:** aceptada
- **Fecha:** 2026-10-15
- **Contexto:** el usuario pidió un LLM gratuito y bueno (resuelve Q1).

## Hechos medidos (✅)

- Equipo: 12 núcleos, 15 GB RAM (13 GB en uso con Docling Serve), sin GPU dedicada (Intel Raptor Lake-U).
- Ollama con `qwen3:8b` instalado: *tool calling* correcto (`search_knowledge` con `query="ventas de 2024"`),
  **4,5 tokens/s**, 32,8 s por llamada corta (incluye carga del modelo). Un turno agéntico de 3–4 pasos
  se estima en 1,5–2 minutos.

## Decisión

**Groq** (capa gratuita, modelo abierto con tool calling) vía `init_chat_model` con el adaptador
OpenAI-compatible (`langchain-openai`, extra `llm-openai`), sin dependencias nuevas. El nombre exacto del
modelo se fija con `GET /openai/v1/models` porque el catálogo rota.

**Revisión (2026-10-15):** el usuario descartó el perfil local Ollama por lento ("no sirve"). El proveedor
`ollama` sigue siendo un valor técnico admitido por la configuración, pero no es un perfil del proyecto.

Las pruebas automáticas usan siempre un modelo falso (nunca la red).

## Consecuencias

- Con Groq, los fragmentos recuperados salen del equipo: no usarlo con documentos confidenciales.
- La capa gratuita tiene límites de peticiones/tokens: el grafo debe tratar `429` como error transitorio
  con *backoff* y el límite de pasos del agente (`WIKI_AGENT_MAX_STEPS`) acota el consumo.

## Alternativas consideradas

- **Gemini Flash (capa gratuita):** buena calidad, pero en la capa gratuita los datos pueden usarse para
  mejorar productos de Google. Queda como alternativa configurable.
- **OpenRouter (modelos `:free`):** catálogo y disponibilidad muy variables.
- **Ollama local (`qwen3:8b`):** privado, pero demasiado lento en este equipo; descartado por el usuario.

## Revisión 2026-10-19 — GPT-OSS 120B en Groq (capa gratuita)

Hechos medidos (✅): modelo `openai/gpt-oss-120b`; límite **8 000 tokens/minuto por organización**.
El agente acumulaba secciones completas y una petición llegó a 19 652 tokens → rechazo
`rate_limit_exceeded`. Además GPT-OSS produce a veces llamadas a herramienta no interpretables
(`tool_use_failed` / "Parsing failed").

Medidas: cada resultado de herramienta se acota (`WIKI_AGENT_MAX_TOOL_CHARS`, 6 000 car.), los
resultados viejos del turno se compactan conservando sus `chunk_id` (`WIKI_AGENT_MAX_TURN_CHARS`,
14 000 car.), reintento del modelo ante salidas no interpretables, `max_retries=6` (el SDK respeta
`retry-after` en 429), `reasoning_effort=low`, y una vuelta de reparación si la respuesta no cita.
Resultado: 3/3 conversaciones correctas con citas, ~30 s cada una. La clave se lee de `.env`
(`GROQ_API_KEY`).
