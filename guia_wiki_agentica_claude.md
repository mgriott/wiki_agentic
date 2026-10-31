# Guía de implementación: Wiki Agéntica basada en Markdown e Information Retrieval

## 1. Objetivo del proyecto

Construir una **Wiki Agéntica** basada en documentos Markdown que permita a agentes de IA buscar, recuperar, explorar y relacionar conocimiento bajo demanda, con trazabilidad hacia las fuentes originales.

El objetivo no es construir únicamente un chatbot con documentos. Se busca desarrollar un sistema de recuperación de información (*Information Retrieval*, IR) en el que los agentes puedan consultar el conocimiento, evaluar resultados, reformular búsquedas, seguir relaciones documentales y reunir evidencia antes de responder.

### Terminología que utilizaremos

- **Information Retrieval (IR):** disciplina que estudia cómo localizar y ordenar información relevante ante una consulta.
- **BM25:** método de ranking léxico que utiliza coincidencias de términos; no requiere embeddings.
- **Índice invertido:** estructura que permite localizar documentos que contienen determinados términos.
- **Agentic Retrieval:** patrón de recuperación en el que un agente puede realizar búsquedas sucesivas, reformular consultas y explorar resultados. No es una única arquitectura universalmente estandarizada.
- **RAG:** arquitectura en la que la información recuperada se utiliza para generar una respuesta. RAG puede utilizar BM25, búsqueda vectorial o búsqueda híbrida.
- **MCP:** protocolo que puede exponer herramientas de búsqueda y consulta a agentes.
- **GraphRAG / recuperación basada en grafos:** enfoques que utilizan entidades y relaciones para recuperar información conectada. Tener enlaces Markdown no significa por sí solo que el sistema sea GraphRAG.

**Nombre descriptivo de trabajo:** *Markdown-based Agentic Knowledge Wiki using Information Retrieval*. Es una descripción de la arquitectura propuesta, no el nombre oficial de un paradigma único.

## 2. Objetivos de diseño

1. Mantener los documentos originales como fuentes de verdad.
2. Crear Markdown canónico sin perder el significado ni la procedencia.
3. Validar la extracción antes de publicar el conocimiento.
4. Mantener metadatos consistentes y verificables.
5. Separar el corpus documental de los índices derivados.
6. Comenzar con SQLite FTS5 + BM25 como línea base léxica.
7. Añadir embeddings, búsqueda híbrida, reranking o grafos solo después de medir su utilidad.
8. Permitir que agentes recuperen evidencia bajo demanda y citen las fuentes.
9. Registrar errores, estados, versiones y resultados de validación.
10. No afirmar que una prueba pasó si no se ha ejecutado y comprobado.

## 3. Estado inicial conocido

Entorno: Kubuntu.

Directorio de trabajo:

```text
~/griott/test_docling
```

Archivos existentes:

```text
Rapture.pdf
Rapture.md
Rapture.yaml
respuesta.json
validate_markdown.sh   # creado anteriormente; revisar su contenido y alcance
```

Flujo ya realizado:

1. Docling Serve instalado mediante Docker.
2. Servicio local levantado en `127.0.0.1:5001`.
3. `Rapture.pdf` enviado a la API REST de Docling Serve mediante `curl`.
4. Respuesta JSON guardada en `respuesta.json`.
5. Markdown extraído del JSON mediante `jq` y guardado como `Rapture.md`.
6. Se revisó la estructura de encabezados Markdown.
7. Se creó `Rapture.yaml`.
8. Se calculó el SHA-256 del PDF.
9. Se registró una fecha de actualización de metadatos.

Hash informado para `Rapture.pdf`:

```text
152f937573b4008198952f2b71492c20a8b05a95bc4a401d132e768c269fa79b
```

Fecha registrada en una actualización posterior de metadatos:

```text
2026-10-15T15:41:05.033163-03:00
```

Nota: esa fecha refleja la actualización de metadatos, no necesariamente la hora exacta en que Docling convirtió el documento.

El usuario informó que la validación técnica básica terminó correctamente. No se debe asumir que la fidelidad del Markdown respecto al PDF está validada: todavía hay que comparar contenido, cifras y tablas.

## 4. Arquitectura objetivo

Flujo lógico de ingesta y publicación:

```text
PDF / DOCX / XLSX / PPTX / TXT / Markdown
                    |
                    v
          Entrada / detección de archivo
                    |
                    v
      Registro del trabajo + hash + estado
                    |
                    v
             Docling Serve
      parseo / OCR cuando corresponda /
         tablas / estructura documental
                    |
                    v
       Markdown / DoclingDocument
                    |
                    v
       Normalización + metadatos canónicos
                    |
                    v
       Validación automática y revisión
             |                 |
           falla              pasa
             |                 |
             v                 v
     Cuarentena/revisión   Corpus aprobado
                               |
                               v
                       Segmentación (chunking)
                               |
                               v
                    Índice invertido / BM25
                               |
                 +-------------+-------------+
                 |                           |
          embeddings opcionales       relaciones wiki
                 |                           |
                 +-------------+-------------+
                               |
                               v
                    Servicio de Retrieval
                      API y/o herramientas MCP
                               |
                               v
                     Agente de recuperación
                busca / evalúa / reformula /
                 sigue enlaces / reúne evidencia
                               |
                               v
                   Respuesta con fuentes trazables
```

El procesamiento de cada documento puede ser secuencial: una etapa solo avanza cuando se cumple la condición de la etapa anterior. El sistema completo puede procesar distintos documentos en paralelo si la carga lo requiere.

La orquestación inicial puede implementarse con Python y una máquina de estados sencilla. No incorporar Kafka, Temporal, LangGraph o una base de datos de grafos hasta que exista una necesidad demostrada. Una cola de trabajos se puede añadir cuando se requiera procesamiento asíncrono o concurrencia.

## 5. Etapa actual: validar el contenido y definir el esquema canónico

### 5.1 Validación del contenido: comparar PDF y Markdown

El script existente `validate_markdown.sh` solo realiza comprobaciones estructurales básicas. Un resultado `PASS` no demuestra que el Markdown sea fiel al PDF.

Desde la terminal:

```bash
cd ~/griott/test_docling

# Información del PDF; requiere pdfinfo
pdfinfo Rapture.pdf | grep -E 'Pages|Page size'

# Tamaño y cantidad de texto del Markdown
wc -l -w -c Rapture.md

# Encabezados
grep -nE '^#{1,6}[[:space:]]+' Rapture.md | head -n 40

# Filas o líneas de tablas Markdown
grep -nE '^\|' Rapture.md | head -n 40

# Inspeccionar Markdown
less Rapture.md
```

Si `pdfinfo` no está disponible, registrar ese hecho y elegir una alternativa sin instalar paquetes innecesarios.

#### Procedimiento de revisión de fidelidad

Comparar visualmente `Rapture.pdf` y `Rapture.md` en:

1. Inicio del documento.
2. Una zona intermedia.
3. Final del documento.
4. Todas las tablas importantes o una muestra representativa si hay muchas.
5. Números, fechas, importes, nombres propios, códigos y unidades.
6. Encabezados y orden de lectura.
7. Páginas con dos columnas, imágenes, gráficos o tablas complejas.
8. Posibles secciones omitidas o texto truncado.

No se debe dar por aprobada la fidelidad solo porque existan encabezados o porque el Markdown tenga muchas palabras. Si hay errores, registrarlos en los metadatos y corregir el pipeline o marcar el documento para revisión.

### 5.2 Esquema canónico de metadatos

El YAML actual es plano. Se propone migrar a un esquema común agrupado. Antes de sobrescribir el archivo, conservar los valores reales y comprobarlos.

Ejemplo de esquema objetivo:

```yaml
id: "DOC-000001"
title: "Rapture"

source:
  file: "Rapture.pdf"
  format: "pdf"
  sha256: "152f937573b4008198952f2b71492c20a8b05a95bc4a401d132e768c269fa79b"

content:
  file: "Rapture.md"
  format: "markdown"
  language: "es"

ingestion:
  tool: "docling-serve"
  processed_at: "2026-10-15T15:41:05.033163-03:00"

validation:
  status: "pending"
  errors: []

publication:
  status: "pending_review"
```

El ejemplo contiene valores conocidos del caso actual, pero deben comprobarse contra los archivos reales. El idioma `es` debe confirmarse inspeccionando el contenido. `processed_at` refleja el momento registrado en la actualización de metadatos, no necesariamente la conversión original; si no se conoce la hora real de conversión, usar un nombre de campo que no implique más certeza de la disponible o registrar la hora de conversión cuando se vuelva a procesar.

Definiciones:

- `id`: identificador estable y único del documento en el corpus.
- `title`: título del documento.
- `source.file`: nombre o ruta lógica del original.
- `source.format`: formato del archivo original.
- `source.sha256`: hash del original, útil para detectar cambios.
- `content.file`: archivo canónico generado.
- `content.format`: formato canónico.
- `content.language`: idioma verificado o detectado.
- `ingestion.tool`: herramienta que procesó el archivo.
- `ingestion.processed_at`: fecha de procesamiento, con semántica clara.
- `validation.status`: `pending`, `passed`, `needs_review` o `failed`.
- `validation.errors`: lista de errores y advertencias.
- `publication.status`: `pending_review`, `approved`, `published` o `quarantined`.

No marcar `validation.status: passed` ni `publication.status: published` hasta que se hayan ejecutado los controles correspondientes.

### 5.3 Validación automática del esquema

Una vez decidido el esquema canónico, implementar un validador Python que compruebe:

- El YAML se puede parsear.
- Los campos obligatorios existen y no son `null` ni cadenas vacías.
- El ID es único dentro del corpus.
- `source.file` y `content.file` existen.
- El hash del archivo original coincide con `source.sha256`.
- El estado de validación pertenece a los valores permitidos.
- Los metadatos son consistentes con la ruta real de los archivos.
- Los errores se reportan claramente, sin publicar el documento si falla un control obligatorio.

Si se utiliza PyYAML y no está instalado, comprobar primero el entorno Python y explicar la dependencia antes de instalarla. No asumir que el paquete está disponible.

## 6. Estructura de carpetas propuesta

Cuando el proceso de un solo documento esté probado, organizar el proyecto de esta manera:

```text
wiki-agentica/
├── sources/             # originales preservados
├── knowledge/           # Markdown canónico aprobado
├── metadata/            # YAML asociado a documentos
├── quarantine/          # documentos fallidos o dudosos
├── reports/              # informes de validación
├── index/                # índices derivados y reconstruibles
├── src/                  # código de ingesta e indexación
└── tests/                # pruebas automatizadas
```

Esta es una estructura propuesta, no una exigencia inmediata. Evitar mover archivos hasta que se haya comprobado que los comandos actuales funcionan y se hayan actualizado las rutas. Los índices son artefactos derivados; la fuente de verdad continúa siendo el corpus documental validado y sus originales.

## 7. Siguiente etapa: segmentación (chunking)

No empezar el chunking hasta haber definido el esquema canónico y la calidad mínima de conversión.

La segmentación debe preservar:

- ID del documento padre.
- Título y ruta de encabezados.
- Contenido del fragmento.
- Orden del fragmento dentro del documento.
- Referencia al archivo original.
- Localizador de origen cuando esté disponible: página PDF, hoja XLSX, sección, etc.
- Hash o versión del documento que generó el fragmento.

Primera estrategia que se debe probar: segmentar por secciones Markdown respetando los encabezados. Si una sección es demasiado larga, dividirla por párrafos o límites controlados, conservando el contexto de sus encabezados.

No elegir un tamaño universal de chunk sin pruebas. Registrar la estrategia y evaluar su impacto en la recuperación. `HybridChunker` de Docling es una alternativa candidata para comparar, no un requisito inicial.

## 8. Indexación inicial: SQLite FTS5 + BM25

Después de validar la segmentación:

1. Crear una base SQLite para el índice.
2. Crear una tabla FTS5 con el texto recuperable y los campos textuales apropiados.
3. Mantener metadatos estructurados y relaciones en tablas normales cuando corresponda.
4. Indexar cada fragmento con ID estable y vínculo al documento padre.
5. Ejecutar consultas de prueba.
6. Devolver ranking, texto, documento, sección y referencia al origen.

BM25 es un método de ranking léxico. No requiere embeddings. SQLite FTS5 dispone de funciones de ranking BM25; se debe comprobar la configuración y el comportamiento con consultas reales.

El índice debe ser reconstruible desde los documentos canónicos aprobados. No debe convertirse en la fuente de verdad.

## 9. Recuperación agéntica e integración MCP

Cuando el Retrieval básico funcione, exponer herramientas con contratos claros, por ejemplo:

- `search_knowledge(query, filters, top_k)`: recuperar documentos o fragmentos ordenados.
- `get_document(document_id)`: recuperar el documento canónico.
- `get_section(document_id, section_id)`: recuperar una sección específica.
- `get_related(document_id)`: devolver enlaces o documentos relacionados.

Los nombres son propuestas para la implementación, no herramientas ya existentes.

El agente podrá:

1. Formular una consulta.
2. Buscar con BM25.
3. Examinar resultados y fuentes.
4. Detectar información faltante.
5. Reformular la consulta o seguir relaciones.
6. Recuperar evidencia adicional.
7. Responder citando las fuentes o declarar que la evidencia es insuficiente.

MCP es una posible interfaz de herramientas, no el motor de búsqueda ni el algoritmo de ranking.

No es necesario introducir LangGraph al principio. Primero probar un ciclo sencillo y controlado; incorporar un framework de flujos agénticos cuando las decisiones, ramificaciones y persistencia lo justifiquen.

## 10. Publicación segura y estados del proceso

Cada documento debe tener un estado de procesamiento explícito. Ejemplo:

```text
RECEIVED
  -> EXTRACTED
  -> NORMALIZED
  -> VALIDATED
  -> CHUNKED
  -> INDEXED
  -> PUBLISHED
```

En caso de error:

```text
FAILED / NEEDS_REVIEW / QUARANTINED
```

Reglas:

- No avanzar si falla un control obligatorio.
- Registrar errores y permitir reintentos limitados.
- Evitar duplicados mediante hash e ID estable.
- Procesar incrementalmente documentos nuevos o modificados.
- No marcar un documento como publicado hasta que los índices obligatorios estén actualizados.
- Si existen índices BM25 y vectorial, definir cómo se sincronizan antes de publicar.
- Preservar permisos y clasificación de los documentos originales.

Para el primer prototipo puede bastar una máquina de estados en Python y un registro SQLite. Añadir colas, Redis, Temporal o Kafka solo cuando la carga y los requisitos de resiliencia lo necesiten.

## 11. Evaluación experimental

La meta es comparar mecanismos de recuperación con un conjunto de preguntas y evidencias esperadas.

Métricas iniciales:

- **Recall@K:** proporción de resultados relevantes recuperados entre los primeros K.
- **Precision@K:** proporción de resultados relevantes entre los primeros K.
- **MRR:** posición del primer resultado relevante, promediada sobre consultas.
- **nDCG@K:** calidad del ranking cuando los resultados tienen distintos grados de relevancia.
- **Latencia:** tiempo de recuperación.
- **Trazabilidad:** capacidad de verificar la fuente de cada fragmento.
- **Calidad de respuesta:** fidelidad de la respuesta generada respecto de la evidencia.

Experimentos por etapas:

1. BM25 como línea base.
2. Búsqueda vectorial sobre el mismo corpus y consultas.
3. Búsqueda híbrida.
4. Reranking de candidatos.
5. Recuperación mediante relaciones documentales.
6. Ciclo de Agentic Retrieval frente a una búsqueda única.

No afirmar que una técnica es superior sin ejecutar pruebas comparables. Mantener constantes el corpus, las consultas y los criterios de relevancia en la medida de lo posible.

## 12. Referencias y proyectos relacionados

Referencia académica guardada:

- **Agentic-R: Learning to Retrieve for Agentic Search**  
  https://aclanthology.org/2026.findings-acl.785/  
  Relevante para estudiar recuperación iterativa y búsqueda agéntica. No debe describirse como un paper dedicado específicamente a una wiki Markdown.

Proyectos mencionados para investigar y comparar:

- Agentic Wiki: https://github.com/agentic-wiki/wiki
- kb-cli: https://github.com/mav-rik/kb-cli
- llm-wiki: https://github.com/sdsrss/llm_wiki
- QMD: https://github.com/tidyinfo/qmd
- Docling: https://github.com/docling-project/docling

Estos enlaces son puntos de partida. Antes de atribuir funciones específicas a cada repositorio, verificar la documentación y el código de la versión actual.

## 13. Criterios de finalización del primer hito

El hito de preparación documental se considera completado cuando:

- [ ] `Rapture.pdf` se conserva como original.
- [ ] `Rapture.md` se revisó contra el PDF en contenido, tablas y cifras.
- [ ] Los problemas de extracción están corregidos o registrados.
- [ ] El esquema canónico de metadatos está definido.
- [ ] `Rapture.yaml` cumple ese esquema y utiliza valores reales.
- [ ] El hash del PDF coincide con el registrado.
- [ ] El estado de validación refleja el resultado real.
- [ ] Existe un validador reproducible que reporta errores.
- [ ] La fuente documental y los índices derivados están separados.

Solo entonces pasar a chunking e indexación.

## 14. Instrucciones para Claude

Actúa como guía técnica del proyecto y continúa desde el estado descrito aquí.

1. Trabaja paso a paso y en español.
2. Da comandos concretos para Kubuntu y explica brevemente qué hace cada uno.
3. Antes de modificar archivos, pide revisar su estado actual o proporciona un comando seguro que lo inspeccione.
4. No inventes resultados de comandos ni afirmes que una validación pasó sin ver su salida.
5. No sobrescribas el YAML actual sin conservar el hash, las fechas y los demás valores reales.
6. Distingue validación estructural de fidelidad semántica respecto al PDF.
7. No avances al chunking hasta cerrar la validación del contenido y el esquema canónico.
8. No avances a BM25 hasta probar una estrategia de segmentación con procedencia.
9. Mantén BM25 como línea base antes de añadir embeddings.
10. No añadas tecnologías innecesarias; justifica cada nueva dependencia.
11. Conserva la trazabilidad desde cada fragmento hasta el Markdown y el archivo original.
12. Separa los hechos confirmados, las propuestas de diseño y las decisiones pendientes.

### Próxima acción concreta

Continuar con el directorio `~/griott/test_docling` y los archivos existentes. Primero revisar la salida de `pdfinfo`, los recuentos de `Rapture.md`, sus encabezados y tablas; después comparar muestras del PDF original con el Markdown. Cuando la fidelidad esté comprobada o las limitaciones queden registradas, definir y validar el esquema canónico definitivo de `Rapture.yaml`. No pasar todavía a chunking ni a indexación.

---

## 15. Terminología de referencia: nombre del enfoque

Esta sección conserva la terminología que utilizaremos para describir el proyecto y distinguir el sistema completo de sus componentes. No implica que exista un único nombre oficial para toda la arquitectura.

### 15.1 Conceptos reales y relación con el proyecto

| Concepto real | Cómo se relaciona con el proyecto |
|---|---|
| **Information Retrieval (IR)** | Disciplina general de recuperación de información. |
| **Agentic Retrieval** | Patrón en el que un agente planifica o itera sus búsquedas para reunir información relevante. La terminología se utiliza, aunque no define un único estándar arquitectónico. |
| **Knowledge Base / Knowledge Wiki** | Repositorio estructurado de documentos y conocimiento. Describe la wiki, pero no especifica por sí solo cómo recupera información. |
| **Lexical Retrieval / BM25** | Recuperación basada en términos e índice invertido, sin necesidad de embeddings. |
| **Retrieval-Augmented Generation (RAG)** | Si se utiliza la información recuperada para fundamentar una respuesta generada por un LLM, el sistema también puede considerarse RAG. No necesita ser vectorial. |
| **Graph-based Retrieval / GraphRAG** | Recuperación que utiliza relaciones o grafos para conectar entidades, conceptos o documentos. No basta con tener enlaces Markdown para afirmar que se implementa GraphRAG. |

**Distinción fundamental:** la arquitectura puede ser una wiki documental consultada mediante recuperación agéntica y, al mismo tiempo, implementar RAG cuando genera respuestas a partir de las fuentes recuperadas. Estas categorías no son incompatibles.

### 15.2 Nombre descriptivo recomendado para el proyecto

Describir la arquitectura en tres niveles:

**El sistema — Markdown-based Knowledge Wiki**

Wiki de conocimiento basada en Markdown, con documentos indexados, metadatos y relaciones.

**El mecanismo de recuperación — Information Retrieval (IR)**

BM25 inicialmente; búsqueda híbrida, reranking y recuperación basada en relaciones como posibles extensiones experimentales.

**El comportamiento de los agentes — Agentic Retrieval / Agentic RAG**

El agente busca, evalúa resultados, formula nuevas consultas y reúne evidencia antes de responder. Si genera respuestas utilizando ese contexto recuperado, el sistema también encaja en la categoría más amplia de Agentic RAG.

Descripción técnica de trabajo:

> **A Markdown-based Agentic Knowledge Wiki using Information Retrieval:** una arquitectura de conocimiento documental que utiliza Markdown como formato canónico, indexación léxica y recuperación bajo demanda para que agentes de IA localicen, exploren y relacionen fuentes verificables.

Esta frase es una descripción de la arquitectura propuesta, no el nombre oficial de un paradigma único.

### 15.3 Referencias académicas y técnicas

- **Agentic-R: Learning to Retrieve for Agentic Search** — [Paper en ACL Anthology](https://aclanthology.org/2026.findings-acl.785/). Referencia para estudiar recuperación iterativa durante búsquedas agénticas. No describirlo como un trabajo dedicado específicamente a una wiki Markdown.
- **Agentic Retrieval-Augmented Generation: A Survey on Agentic RAG** — [Paper en arXiv](https://arxiv.org/abs/2501.09136). Referencia para revisar terminología, arquitecturas y patrones de Agentic RAG.
- **Microsoft GraphRAG** — [Documentación oficial](https://microsoft.github.io/graphrag/). Referencia para distinguir una wiki con enlaces de una arquitectura que construye y consulta un grafo de conocimiento.

### 15.4 Criterio para continuar el proyecto

Mantener como objetivo una **Markdown-based Agentic Knowledge Wiki**, comenzando por la ingesta con Docling, la indexación BM25 y la recuperación agéntica. Añadir embeddings, búsqueda híbrida, reranking y grafos solo cuando se puedan evaluar sus aportes mediante experimentos comparables. Distinguir siempre el sistema completo, el método de recuperación y el comportamiento del agente.
