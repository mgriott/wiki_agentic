# ADR-037 — Claude (API de Anthropic) como proveedor alternativo, con interruptor

- **Estado:** aceptada (2026-12-18). Pendiente de cierre con el usuario: cargar la clave y probar en real.
- **Contexto:** el chat usa un modelo local (Ollama remoto). Se quiere poder usar también Claude sin quitar el
  local y cambiar entre ambos a voluntad. `anthropic` ya existía como valor de `WIKI_LLM_PROVIDER` (ADR-016), pero
  no funcionaba: enviaba `temperature=0.0` (Sonnet 5.5 responde 400), heredaba `WIKI_LLM_MODEL` (un modelo
  local), no leía la clave desde `.env`, y el sondeo de `wiki doctor` era «sin sondeo».

## Decisión

1. **Interruptor = `WIKI_LLM_PROVIDER`** (`ollama` | `anthropic`); no se crea una variable nueva. Un único punto
   (`adapters/outbound/llm/provider.py`) decide cómo se arma cada modelo; el resto de la app no lo sabe.
2. **Modelo propio de Claude:** `WIKI_CLAUDE_MODEL` (vacío = `claude-sonnet-5-5`). `WIKI_LLM_MODEL` sigue siendo el
   del servidor local, así que cambiar de proveedor no obliga a tocar el modelo.
3. **Clave:** `ANTHROPIC_API_KEY` (sin prefijo, estándar), solo desde el entorno o el `.env` real (ignorado por
   git). Es `SecretStr`, se añade a los secretos que la telemetría redacta y nunca se imprime.
4. **Parámetros de Claude:** sin `temperature` (rechazada por la API); `thinking={"type":"between_tools"}`
   (sin razonamiento previo, análogo al «no pensar» de Ollama; evita que el razonamiento consuma `max_tokens`).
5. **Variables vacías = ausentes** (`env_ignore_empty=True`): Compose/scripts las pasan vacías.
6. **Producción:** `WIKI_ENVIRONMENT=production` + `anthropic` falla al arrancar (Settings). La app no tenía
   noción de ambiente; el valor por defecto es `development`.
7. **Datos:** ADR-033 ya retiene `confidential`/`restricted` del chat con proveedores en la nube. Las fichas
   (ADR-030) siguen siendo solo del modelo local: con `anthropic`, `summary_model()` devuelve `None`
   (`WIKI_SUMMARY_MODEL` nombra un modelo local).
8. **`wiki doctor`** sondea `GET /v1/models/{modelo}` (gratis, no gasta tokens): 200 OK, 404 sin modelo,
   401/403 clave rechazada. Ignora `WIKI_LLM_BASE_URL` (apunta a Ollama).
9. **Scripts:** `scripts/cambiar-modelo.sh estado|claude|ollama` (edita el `.env`; reinicia con
   `WIKI_RESTART_CMD` si existe) y `scripts/dev.sh claude|ollama` (carga la clave de
   `~/.config/wiki-agentica/claude.env`, permisos 600, solo en el proceso del servidor).

## Alternativas descartadas

- **Variables `ASISTENTE_PROVEEDOR`/`OLLAMA_*`/`CLAUDE_MODEL`** (diseño de otra app): duplicarían `WIKI_LLM_*`.
- **`estado()` con caché de 30 s antes de cada respuesta:** el chat ya degrada a modo sin LLM (ADR-018) y
  `wiki doctor` sondea; añadir otra capa sería redundante.
- **Docker Compose / `docker compose up --no-deps`:** la app no corre en contenedor (solo Jaeger está en
  `compose.yaml`).

## Consecuencias y pendientes

- Requiere `uv sync … --extra llm-anthropic` (ya estaba en `uv.lock`; sin cambios al lockfile).
- Sin probar contra la API real (aún no hay clave): todo el diseño está verificado con pruebas sin red.
- Primera respuesta real: revisar si `max_tokens=1024` basta con Claude y si las citas se verifican igual.
- Calidad de respuestas con Claude vs. local (`wiki eval --answers`): sin medir.
