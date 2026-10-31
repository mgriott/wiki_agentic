# ADR-026 — Conversión nativa de formatos de texto (MD, TXT y CSV opcional)

- **Estado:** aceptada
- **Fecha:** 2026-10-27
- **Contexto:** mejoras de la guía (`guia_wiki_agentica_claude.md` §4 y §10): ingesta eficiente de muchos
  archivos de distintos tipos.

## Problema

Todo original pasaba por Docling Serve, incluidos los que ya son texto (Markdown y CSV); TXT estaba
deshabilitado. Cada archivo costaba una petición HTTP con *polling* y dependía de que el contenedor estuviera
arriba, sin ganar estructura: Docling no puede extraer de un `.md` más de lo que ya tiene.

## Decisión

1. `RoutingConverter` (adaptador) implementa `DocumentConverter` y elige el conversor por formato:
   `NativeTextConverter` para los formatos de `WIKI_NATIVE_FORMATS` y Docling para el resto.
2. Por defecto `WIKI_NATIVE_FORMATS=md,txt`. CSV queda **opcional** (`md,txt,csv`) hasta comparar su
   resultado con el de Docling en un corpus real.
3. TXT se habilita por defecto (`WIKI_SUPPORTED_FORMATS` lo incluye).
4. Conversión:
   - **MD:** se conserva el texto, en UTF-8 (BOM fuera) y con saltos de línea LF.
   - **TXT:** los párrafos se conservan y se escapan los prefijos que Markdown interpretaría (`#`, `-`, `1.`,
     `>`, ` ``` `…), para que un texto plano no invente títulos ni listas.
   - **CSV:** una tabla Markdown con `csv.Sniffer` (`,` `;` tab `|`).
   - Si el archivo no es UTF-8 se lee como latin-1, que nunca falla.
5. Sin dependencias nuevas: solo la biblioteca estándar.
6. **Procedencia:** el YAML registra `ingestion.tool: native` y `endpoint: native`, con horas reales de
   conversión. La telemetría emite `native.convert`.
7. **La gobernanza no cambia:** normalización, validación estructural, fidelidad contra el extractor de
   referencia de texto plano, revisión y publicación atómica siguen igual.

## Evidencia

Medido el 2026-10-27 con Docling Serve apagado, en un directorio de datos temporal:

- **Lote:** 41 MD/TXT publicados y 1 DOCX en FAILED. El DOCX necesita Docling y el lote siguió.
- **Tiempo:** 5,8 s en total, CLI incluida.
- **Segunda pasada:** 1,4 s, con los 41 omitidos por hash.
- **Regresión de búsqueda** (`wiki eval`, base-v1): las mismas métricas antes y después
  (R@8 0,932; MRR 0,779; nDCG@8 0,809).
- **Corridas:** `eval/runs/20261027T201146Z-pre-guia` y `eval/runs/20261027T202759Z-post-guia`.

## Consecuencias

- Los MD/TXT se publican aunque Docling esté caído, y sin su latencia.
- El Markdown recibido se indexa tal cual, incluido un *front matter* propio si lo trae.
- Para comparar con la conversión de Docling, se quita el formato de `WIKI_NATIVE_FORMATS`.
