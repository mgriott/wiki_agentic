# ADR-027 — Clasificación de documentos (registro y filtro; aplicación en el chat: ADR-033)

- **Estado:** aceptada. La aplicación en el chat quedó resuelta en ADR-033 (opción (a)).
- **Fecha:** 2026-10-27
- **Contexto:** guía §10, "Preservar permisos y clasificación de los documentos originales". No había ningún
  campo de acceso en el modelo.

## Decisión

1. **Campo nuevo** `access.classification` en el YAML canónico, con valores
   `public | internal | confidential | restricted`.
   - Por defecto vale `WIKI_DEFAULT_CLASSIFICATION`, que es `internal`.
   - Se fija al subir: `wiki ingest --classification`, o el campo `classification` del POST de la API.
   - Una versión nueva (`--replaces` o una edición desde Obsidian) **hereda** la clasificación de la anterior,
     salvo que se indique otra.
2. **Compatibilidad hacia atrás:** el campo es opcional en el esquema (v1). Los YAML anteriores no se
   reescriben, no cambian sus hashes y se tratan como `internal`.
3. **Índice:** la clasificación y el nombre del archivo original se copian a `indexed_documents`.
   - Esto hace posible filtrar (`search_knowledge(..., classifications=...)` en MCP y
     `wiki search --classification`) y mostrar el archivo de origen en cada resultado.
   - El índice es derivado: los documentos indexados antes de esta ADR toman los valores por defecto hasta el
     próximo `wiki reindex`.
4. **Fuera de alcance: los permisos del sistema de archivos.** La API recibe bytes sin propietario ni modo, y
   copiar permisos POSIX de la máquina del usuario no tendría significado en el servidor.

## Decisión pendiente → resuelta en ADR-033

Cómo **aplicar** la clasificación en el chat. Opciones:

- **(a)** No enviar fragmentos `confidential`/`restricted` a un LLM en la nube (Groq) y usar solo Ollama local
  o el modo sin LLM para ellos.
- **(b)** Excluirlos de la búsqueda del chat salvo que el usuario lo pida.
- **(c)** Solo marcarlos en la respuesta.

La recomendación es **(a)**, coherente con BRIEF Q1 ("Ollama para documentos sensibles"). Cambia el
comportamiento del chat, así que no se implementa sin aprobación.
