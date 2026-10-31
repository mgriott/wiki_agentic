# ADR-013 — Respuestas por defecto a Q1–Q11 del brief

- **Estado:** aceptada provisionalmente (el responsable de producto puede revocarla)
- **Fecha:** 2026-10-15

Según §26 del brief, ante preguntas abiertas sin respuesta se aplica la recomendación y se registra.

| # | Decisión aplicada | Dónde se refleja |
|---|---|---|
| Q1 | **Resuelta por el usuario (2026-10-15):** LLM gratuito → Groq (ADR-016). | ADR-016 |
| Q2 | Política `provisional` para documentos no verificables, con aviso. | `Settings.publication_policy` |
| Q3 | **Confirmada por el usuario (2026-10-15):** React + Vite + TypeScript. | E7 |
| Q4 | Legados `.doc/.xls/.ppt` se detectan (`SourceFormat.LEGACY_OLE`) y se rechazan. | `DEFAULT_SUPPORTED_FORMATS` |
| Q5 | Metadatos en YAML *sidecar*. | ADR-007 |
| Q6 | Versionado solo explícito (`replaces_doc_id`). | `IngestionJob.replaces_doc_id` |
| Q7 | Solo `127.0.0.1` sin autenticación en el MVP. | `Settings.host` |
| Q8 | Notas del orador y encabezados/pies se incluyen si Docling los entrega. | E2 |
| Q9 | Se usa el Docling Serve existente vía `WIKI_DOCLING_URL`. | `Settings.docling_url` |
| Q10 | Corpus en español e inglés (stopwords es/en). | E4 |
| Q11 | Detector de formato por firma propia (sin libmagic). | E2.3 |
