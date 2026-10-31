# ADR-017 — Procedencia de páginas por marcadores de salto de página (Docling Serve 1.37)

- **Estado:** aceptada
- **Fecha:** 2026-10-15

## Hechos verificados (✅)

- El Docling Serve desplegado es **1.37.0** (docling 2.138.0), no la 1.21.0 sobre la que se escribió
  el brief. Su OpenAPI (`/openapi.json`) expone, además de lo descrito en §6.1:
  - `md_page_break_placeholder`: texto que se inserta entre páginas en el Markdown.
  - `do_pdf_heading_hierarchy` (por defecto `false`): infiere niveles de encabezado en PDF desde
    marcadores, numeración y estilo. Sin él, todos los encabezados quedan al mismo nivel.
  - `GET /v1/status/poll/{id}?wait=s` (long-poll) y `PublicFailureInfo.retryable` en los fallos.
  - `from_formats` admite también `doc`, `xls`, `ppt`, `rtf`, ODF, EPUB, email, LaTeX, audio y video.
  - Endpoints de chunking (`/v1/chunk/hybrid|hierarchical/...`) — alternativa a comparar en E8.
- Conversión real de `Rapture.pdf` (async, `md`+`json`, marcador `<!-- wiki:page-break -->`):
  `success` en 61 s, **44 marcadores para 45 páginas** y el mapa de páginas coincide con
  `prov.page_no` del JSON en **361/364** textos (las 3 diferencias son textos repetidos en el
  documento: la búsqueda devuelve la primera aparición).

## Decisión

1. Se pide `md_page_break_placeholder=<!-- wiki:page-break -->`. Tras normalizar, `domain/pages.py`
   retira los marcadores (cada uno se sustituye por un párrafo en blanco, el resultado sigue
   normalizado) y guarda un `PageMap` con el desplazamiento de inicio de cada página. El chunking
   obtiene las páginas de cada fragmento por desplazamiento de caracteres.
2. El emparejamiento por prefijos contra el JSON (§12) queda para formatos sin páginas fijas
   (hojas de XLSX, diapositivas de PPTX) y como verificación cruzada.
3. Se activa `do_pdf_heading_hierarchy=true` por defecto (configurable).
4. El cliente no reintenta: clasifica errores como transitorios (red, 408/425/429/5xx, timeout de
   sondeo, `retryable=true`) o definitivos, y la `RetryPolicy` del nodo `convert` decide.

## Pendiente (❓)

- **Q4 (formatos legados):** Docling 1.37 declara soporte de `doc/xls/ppt`. Hoy se siguen
  rechazando (ADR-013) hasta probarlos con archivos reales; si funcionan, basta con añadirlos a
  `WIKI_SUPPORTED_FORMATS` y mapear `LEGACY_OLE` al subtipo correcto.
