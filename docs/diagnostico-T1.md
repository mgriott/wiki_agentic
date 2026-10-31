# Diagnóstico T1 — ¿por qué el chat no trae lo que se espera? (2026-10-19)

## Configuración

| | |
|---|---|
| Proveedor / modelo | Groq `openai/gpt-oss-120b`, `reasoning_effort=low` (por variable de entorno; el `.env` sigue en Ollama) |
| Límites | `max_steps=6`, `max_tool_chars=6000`, `max_turn_chars=14000`, ventana no declarada |
| Corpus | `default`: DOC-000001 *El Rapto*, DOC-000002 *Informe anual*, DOC-000003 *El Quinto Sello* |
| Preguntas | `eval/datasets/t1-semilla.yaml`: 11 preguntas propuestas por Claude Code (10 con respuesta, 1 `unanswerable`). **Hay que sumar las preguntas reales del usuario.** |
| Volcados | `data/traces/20261019T*__T1-q*.jsonl` (`--debug`, ADR-018) |
| Ollama | No se pudo usar: OOM al cargar `qwen3:8b` (ver `docs/estado-fase2.md`). La comparación entre modelos queda pendiente. |

Método: cada pregunta se corrió en modo depuración. Se cruzaron los fragmentos *gold* (resueltos por cita textual)
con lo que llegó al LLM, separando **extracto** (resultado de búsqueda), **texto íntegro entregado** y
**omitido por recorte**. Por último se revisó la respuesta a mano.

## Resultados

| Id | Pregunta (resumen) | Resultado | Fallo | Evidencia |
|---|---|---|---|---|
| q01 | Las tres cosas antes de que el Señor aparezca | ❌ "EVIDENCIA INSUFICIENTE" teniendo la respuesta | **D** + herramienta | `c0044` llegó solo como extracto. `get_section s0001`: 88 360 → 3071 car., **1 de 52 fragmentos entregado; `c0044`/`c0045` omitidos**. Además pidió `s0026`, una sección inventada. Agotó los 6 pasos. El modelo lo dijo: "necesitaría el texto completo de c0044". |
| q02 | Dónde y cuándo se predicó El Rapto | ✅ 4/12/1965, Ramada Inn, Yuma | — | Correcta, pero gastó 2 de 6 pasos en secciones inventadas (`s0071`, `s0205`). |
| q03 | División de la noche en vigilias | ❌ Respuesta sin LLM | **E** (proveedor) | Groq devolvió `tool_use_failed` 3 veces. El respaldo de ADR-018 funcionó: listó fragmentos con el *gold* `c0043` en el puesto 1. |
| q04 | Qué representa la trompeta | ✅ Fiesta de las trompetas, Cena del Cordero | — | `s0002` recortada (20 777 → 5767), pero el *gold* `c0055` quedó entre los entregados. Una sección inventada. |
| q05 | Historia del águila y las gallinas | ⚠️ Parcial y con una distorsión | **D** → C | El *gold* `c0031` solo llegó como extracto. Sección inventada `s0018`; leyó secciones equivocadas; agotó los pasos. La respuesta dice que la madre águila "lo crió junto a gallinas" (falso: lo crió una gallina y la madre lo encontró). |
| q06 | Fechas y lugar de los Siete Sellos | ❌ Respuesta sin LLM | **E** + D | `tool_use_failed` repetido. Antes, `get_section s0003`: 70 575 → 2675 car. |
| q07 | Por qué no hay ser viviente en el Quinto Sello | ⚠️ Parcial: dice *que* no hay, no *por qué* | **A** + D | Ninguna búsqueda trajo el *gold* `c0024` (BM25 aislado: fuera del top 20). `get_section s0002` lo omitió (1 de 38 entregados). Sección inventada `s000?`. |
| q08 | Quiénes son las almas bajo el altar | ⚠️ Parcial: falta "son Israel" | **D** | El *gold* `c0051` solo llegó como extracto. `get_section s0003`: 1 de 44 entregados, `c0051` omitido. Agotó los pasos. |
| q09 | Facturación 2024 y margen | ✅ 1250 M, 18 % | — | Un paso. |
| q10 | Perspectivas del próximo ejercicio | ✅ completa | — | Dos reintentos por `tool_use_failed` antes de responder. |
| q11 | ¿Quién fundó Rapture? (`unanswerable`) | ✅ Abstención correcta | — | Dos secciones inventadas y pasos agotados, pero la abstención fue correcta. |

**Totales:** 5 ✅ · 3 ⚠️ parciales · 3 ❌ (de 11).

## Distribución de causas

| Causa | Preguntas | Comentario |
|---|---|---|
| **D. Contexto recortado** | q01, q05, q06, q07, q08 (5) | La causa dominante. Los sermones casi no tienen encabezados: secciones de 55 000–88 000 caracteres, de las que `get_section` entrega **1 a 3 fragmentos**. Los resultados de búsqueda solo traen un extracto de unos 24 tokens, y **no había forma de leer un fragmento completo**. |
| **Herramienta: `section_id` inventado** | q01, q02, q04, q05, q07, q11 (6) | `search_knowledge` no devolvía `section_id`, aunque el prompt decía que sí. El modelo lo deducía del ordinal del fragmento (`c0071` → `s0071`). Desperdicia pasos y empuja hacia el límite. |
| **Límite de pasos** | q01, q05, q08, q11 (4) | Consecuencia de las dos anteriores. |
| **E. Falla del proveedor** (nueva) | q03, q06 (+ reintentos en q10) | Groq `tool_use_failed` intermitente con `gpt-oss-120b`. No es mala síntesis: el modelo nunca llegó a responder. |
| **A. Recuperación** | q07 (1) | Coincide con `wiki eval` (Recall@20 = 0,90; q07 fuera del top 20). |
| **B. Parada prematura** | — | No se observó como causa principal. |
| **C. Mala síntesis** | q05 (secundaria) | La distorsión de q05 sale de responder desde un extracto. No hubo casos con buena evidencia íntegra y mala respuesta. |

**Conclusión: el reclamo "el LLM no sintetiza bien la evidencia" no se sostiene con estos datos.** En ningún
caso el modelo tuvo el texto íntegro de la evidencia y respondió mal. El problema es que **casi nunca le llega
el texto íntegro**: por las herramientas (sin lectura de fragmento, sin `section_id`) y por los recortes en
secciones gigantes. Se agrega la categoría **E (falla del proveedor)** a la taxonomía, porque sin `--debug` se
confundiría con C.

## Acciones

| Acción | Fallo | Estado |
|---|---|---|
| `section_id` en los resultados de búsqueda | Herramienta | ✅ Hecho (F2-E6a) |
| Herramienta `read_passage(chunk_id, before, after)`: texto íntegro y vecinos | D | ✅ Hecho (F2-E6a) |
| El prompt y la nota de recorte guían hacia `read_passage` | D | ✅ Hecho (F2-E6a) |
| Repetir la corrida con los arreglos y comparar | — | ✅ q01–q04 (4/4 correctas, −55–80 % de tokens); q05–q11 pendientes por la cuota diaria de Groq |
| Chunking que respete los párrafos numerados de los sermones o secciones sintéticas por tamaño | D | Propuesto (F2-E7) |
| Expansión de consultas o stemming para q07 | A | Propuesto (F2-E7) |
| Reintento con otro modelo ante `tool_use_failed` repetido | E | Propuesto |
| Preguntas reales del usuario en el dataset | — | **Pendiente del usuario** |

## Comparación: antes y después de F2-E6a

Misma semilla, mismo modelo y misma configuración. Cambios: `section_id` en los resultados, la herramienta
`read_passage` y el prompt.

| Id | Antes | Después | Herramientas (antes → después) | Tokens de entrada estimados (antes → después) |
|---|---|---|---|---|
| q01 | ❌ "EVIDENCIA INSUFICIENTE" | ✅ aclamación, voz, trompeta `[c0044]` | 6 → 2 (`search` + `read_passage`) | 20 958 → 3755 |
| q02 | ✅ | ✅ | 6 → 2 | 10 927 → 3607 |
| q03 | ❌ falla del proveedor | ✅ tres vigilias con sus horarios | 1 → 2 | 1202 (fallido) → 3819 |
| q04 | ✅ | ✅ (otro matiz: cita `c0058`, "la trompeta de Dios sonará primero") | 4 → 2 | 9047 → 3980 |
| q05–q11 | — | **sin medir**: Groq devolvió 429 por la **cuota diaria de tokens** (TPD) de `gpt-oss-120b`, agotada por la primera corrida. El respaldo sin LLM respondió en las 7. | — | — |

Lectura (4 preguntas, una sola corrida: indicativo, no concluyente):
- Las 4 correctas, con 2 herramientas cada una y sin secciones inventadas ni límite de pasos.
- **Entre un 55 % y un 80 % menos de tokens por pregunta.** Importa para la cuota de Groq (8000 tokens por minuto
  y un límite diario) y para la ventana de 4096 tokens de Ollama.
- q04 cambió de matiz: antes citaba la "fiesta de las trompetas" (`c0055`, el *gold*); ahora cita `c0058`. Es correcta
  pero menos completa. Es un caso para la cobertura de `answer_points` de F2-E5b.

**Pendiente:** repetir q05–q11 cuando se renueve la cuota diaria (el *script* está en el *scratchpad* de la sesión;
pasará a `wiki eval --answers` en F2-E5b).
