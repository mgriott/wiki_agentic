# Registro de decisiones de arquitectura (ADR)

| ADR | Decisión | Estado |
|---|---|---|
| [ADR-001](ADR-001-arquitectura-hexagonal-puertos-y-adaptadores.md) | Arquitectura hexagonal (puertos y adaptadores) | aceptada |
| [ADR-002](ADR-002-langgraph-para-ambos-grafos-ingesta-y-chat.md) | LangGraph para ambos grafos (ingesta y chat) | aceptada |
| [ADR-003](ADR-003-el-chat-es-un-stategraph-propio-con-nodo-de-verifi.md) | El chat es un StateGraph propio con nodo de verificación de citas | aceptada |
| [ADR-004](ADR-004-docling-serve-via-http-adaptador-no-la-libreria-do.md) | Docling Serve vía HTTP (adaptador), no la librería docling embebida | aceptada |
| [ADR-005](ADR-005-sqlite-para-registro-indice-fts5-y-checkpoints-lan.md) | SQLite para registro, índice FTS5 y checkpoints LangGraph (3 archivos separados), WAL activado | aceptada |
| [ADR-006](ADR-006-bm25-fts5-como-linea-base.md) | BM25 (FTS5) como línea base | aceptada |
| [ADR-007](ADR-007-metadatos-en-yaml-sidecar-por-documento-el-markdow.md) | Metadatos en YAML sidecar por documento; el Markdown canónico queda limpio (sin front matter) | aceptada |
| [ADR-008](ADR-008-cola-secuencial-por-workspace-un-solo-worker-de-in.md) | Cola secuencial por workspace: un solo worker de ingesta procesa un documento a la vez; el chat corre en paralelo en el servidor web | aceptada |
| [ADR-009](ADR-009-proveedor-llm-agnostico-via-init-chat-model-detras.md) | Proveedor LLM agnóstico vía init_chat_model detrás de un puerto; modo sin LLM (solo recuperación) para pruebas y operación degradada | aceptada |
| [ADR-010](ADR-010-workspace-desde-el-dia-1-en-el-modelo-de-datos-y-e.md) | Workspace desde el día 1 en el modelo de datos y en las rutas (default en el MVP) | aceptada |
| [ADR-011](ADR-011-identidad-de-documento-cada-archivo-con-hash-nuevo.md) | Identidad de documento: cada archivo con hash nuevo es un documento nuevo; una nueva versión solo se declara explícitamente (replaces_doc_id) | aceptada |
| [ADR-012](ADR-012-la-publicacion-de-una-version-es-atomica-en-el-ind.md) | La publicación de una versión es atómica en el índice (una transacción reemplaza los fragmentos de la versión anterior) | aceptada |
| [ADR-013](ADR-013-respuestas-por-defecto-q1-q11.md) | Respuestas por defecto a Q1–Q11 del brief | aceptada |
| [ADR-014](ADR-014-dominio-dataclasses-y-maquina-de-estados.md) | Dominio con dataclasses y máquina de estados ampliada | aceptada |
| [ADR-015](ADR-015-puertos-sync-async-y-checkpointer.md) | Puertos síncronos/asíncronos y checkpointer async | aceptada |
| [ADR-016](ADR-016-proveedor-llm-gratuito-groq.md) | Proveedor LLM gratuito: Groq | aceptada |
| [ADR-017](ADR-017-procedencia-por-marcadores-de-pagina.md) | Procedencia de páginas por marcadores de salto de página (Docling Serve 1.37) | aceptada |
| [ADR-018](ADR-018-depuracion-del-chat-volcados-locales-y-respaldo.md) | Depuración del chat: volcados locales, ventana declarada y respaldo ante falla del LLM | aceptada |
| [ADR-019](ADR-019-contrato-de-eventos-de-observabilidad.md) | Contrato común de eventos de observabilidad | aceptada |
| [ADR-020](ADR-020-herramientas-de-observabilidad.md) | Herramientas de observabilidad (almacén SQLite local; sin OTel/Prometheus por ahora) | aceptada |
| [ADR-023](ADR-023-expansion-de-consulta-por-raiz-snowball.md) | Expansión de consulta por raíz (Snowball, español) | aceptada |
| [ADR-024](ADR-024-servidor-mcp-de-solo-lectura.md) | Servidor MCP de solo lectura (SDK oficial `mcp` 2.x) | aceptada |
| [ADR-021](ADR-021-boveda-obsidian-metadatos-hibridos.md) | Bóveda Obsidian: metadatos híbridos y páginas envueltas (modifica ADR-007) | aceptada |
| [ADR-022](ADR-022-ediciones-desde-obsidian.md) | Ediciones manuales desde Obsidian (detección por hash, sin watcher) | aceptada |
| [ADR-025](ADR-025-busqueda-previa-del-chat.md) | Búsqueda previa del chat (prefetch) y abstención no literal | aceptada |
| [ADR-026](ADR-026-conversion-nativa-de-formatos-de-texto.md) | Conversión nativa de formatos de texto (MD, TXT; CSV opcional) | aceptada |
| [ADR-027](ADR-027-clasificacion-de-documentos.md) | Clasificación de documentos: registro y filtro (aplicación en el chat: ADR-033) | aceptada |
| [ADR-028](ADR-028-rerank-con-cross-encoder-onnx.md) | Rerank de la búsqueda con un cross-encoder multilingüe ONNX (mMiniLM, 10 candidatos) | aceptada |
| [ADR-029](ADR-029-preguntas-sobre-el-tema-del-documento.md) | Preguntas sobre el tema del documento: dataset temas-v1 y respaldo por empate BM25 | aceptada |
| [ADR-030](ADR-030-resumenes-jerarquicos-generados.md) | Fichas (resúmenes jerárquicos generados) para preguntas amplias; solo LLM local | aceptada |
| [ADR-031](ADR-031-busqueda-hibrida-semantica.md) | Búsqueda híbrida: semántica por ventanas (e5-small ONNX) + BM25 con RRF, activa en .env | aceptada |
| [ADR-032](ADR-032-cobertura-por-documento-nombrado.md) | Cobertura por documento nombrado: preguntas que comparan garantizan evidencia de cada documento | aceptada |
| [ADR-033](ADR-033-clasificacion-en-el-chat.md) | Clasificación en el chat: confidential/restricted no llegan a un LLM en la nube | aceptada |
| [ADR-034](ADR-034-decisiones-de-cierre-fase2.md) | Cierre de decisiones: reformulación de consultas descartada, chat v2 aplazado, fichas por el servidor | aceptada |
| [ADR-035](ADR-035-rerank-enfocado-y-bd-vectorial.md) | Rerank enfocado y nomic rechazados; BD vectorial no hace falta (umbral 50 000 vectores / 150 ms) | aceptada |
| [ADR-036](ADR-036-contexto-en-vectores-rechazado.md) | Contexto «título > sección» en los vectores: medido y rechazado (temas-v1 R@8 .556→.417); apagado | aceptada |
