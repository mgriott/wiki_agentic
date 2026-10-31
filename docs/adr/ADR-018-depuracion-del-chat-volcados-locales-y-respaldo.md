# ADR-018 — Depuración del chat: volcados locales, ventana declarada y respaldo ante falla del LLM

- **Estado:** aceptada
- **Fecha:** 2026-10-19
- **Contexto:** FASE2 · T1 (arreglos inmediatos)

## Hechos verificados (✅)

- Con `WIKI_LLM_PROVIDER=ollama` y `qwen3:8b`, el chat devolvía `OpenAIConnectionError: Connection error`.
  `journalctl -u ollama` muestra la causa: `ollama.service: Failed with result 'oom-kill'` al cargar el modelo
  (5,4 GB de pico, con ≈5 GB disponibles en un equipo de 15 GB y sin GPU).
- El mismo log muestra `n_ctx = 4096` (`n_ctx_seq (4096) < n_ctx_train (40960)`): Ollama usa una ventana de
  4096 tokens si no se fija otra.
- El adaptador usa la API de Ollama compatible con OpenAI (`/v1`). `num_ctx` no se puede pasar por petición
  en esa API; se fija en el servidor (`OLLAMA_CONTEXT_LENGTH`) o en un Modelfile (`PARAMETER num_ctx`).
  *Pendiente de confirmar empíricamente:* no se probó `extra_body.options` para no provocar otro OOM.
- `GET /models` de Groq responde con la clave del `.env`; `openai/gpt-oss-120b` está disponible y
  `llama-3.3-70b-versatile` no.

## Decisión

1. **Volcados locales.** `wiki ask --debug` y `POST /chat` con `"debug": true` vuelcan la ejecución completa
   (pregunta, configuración, contexto exacto enviado al LLM, resultados de herramientas antes y después del
   recorte, salida y evento `final`) en `data/traces/<fecha>__<thread>.jsonl`. Nunca salen del equipo.
   La retención es de `WIKI_TRACE_RETENTION_DAYS` días (7 por defecto) y se aplica en cada escritura.
   Puerto `TraceSink` en `application/ports`; adaptador `adapters/outbound/traces/jsonl.py`. Sin
   dependencias nuevas. Sin `debug` no se registra contenido.
2. **Configuración visible.** Cada ejecución depurada emite `debug_run_config` (proveedor, modelo, ventana,
   `max_steps`, `max_tool_chars`, `max_turn_chars`). `debug_llm_input` incluye `est_tokens` (caracteres / 2,5, medido el 2026-10-19)
   y `context_window`; el CLI avisa cuando el prompt estimado excede la ventana.
3. **Ventana declarada.** `WIKI_LLM_NUM_CTX` declara la ventana real del modelo. No se envía al proveedor:
   `doctor` la compara con lo que informa Ollama (`/api/ps` `context_length` o el Modelfile).
4. **Sondeo real en `doctor` y `/health`.** Groq/OpenAI: `GET /models` (clave válida y modelo disponible).
   Ollama: servicio arriba, modelo descargado (`/api/tags`), ventana (`/api/show`, `/api/ps`) y si el modelo
   cabe en la memoria disponible (`/proc/meminfo`, margen ×1,15). Sin generar tokens, con timeout de 5 s.
5. **Respaldo.** Si la llamada al LLM falla (conexión, OOM, timeout, cuota) en `agent` o `force_answer`, el grafo
   pasa a `retrieve_only`: responde con los fragmentos más relevantes y sus citas, y agrega la advertencia
   `el LLM no respondió (<Tipo>: <mensaje>); respuesta en modo sin LLM`. Las salidas no interpretables
   siguen reintentándose como antes.

## Consecuencias

- Los volcados contienen texto de documentos y preguntas: son datos locales y sensibles, y `data/` está en
  `.gitignore`. El contrato de eventos de FASE2 (F2-E1) los absorberá como vista de la traza protegida.
- `/health` hace una petición de red al proveedor configurado (con un tiempo máximo de 5 s).
