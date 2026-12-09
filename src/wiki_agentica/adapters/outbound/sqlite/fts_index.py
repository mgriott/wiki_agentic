"""Índice léxico SQLite FTS5 + BM25 (§17). DERIVADO y reconstruible (``reindex``).

* Publicación atómica: ``BEGIN IMMEDIATE`` → borrar fragmentos previos del documento → insertar →
  actualizar ``indexed_documents`` → ``COMMIT`` (ADR-012). El chat nunca ve versiones mezcladas.
* Ranking ``bm25(chunks_fts, w_title, w_headings, w_content)``; ``score = -bm25`` (mayor = mejor).
"""

from __future__ import annotations

import json
import sqlite3
from array import array
from collections.abc import Sequence
from datetime import datetime

from wiki_agentica.adapters.outbound.sqlite.connection import Database
from wiki_agentica.application import telemetry
from wiki_agentica.application.ports.search import (
    Embedder,
    IndexedDocument,
    SearchQuery,
    SummaryHit,
)
from wiki_agentica.domain.models import Chunk, Locator, SearchHit, Section
from wiki_agentica.domain.query import TermExpander, sanitize_fts_query
from wiki_agentica.domain.states import Classification, LocatorKind, SourceFormat, Verification
from wiki_agentica.domain.text import IMAGE_PLACEHOLDER
from wiki_agentica.domain.windows import split_windows, window_context, with_context

MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE chunks (
        chunk_id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL,
        doc_id TEXT NOT NULL,
        version INTEGER NOT NULL,
        ordinal INTEGER NOT NULL,
        section_id TEXT NOT NULL,
        heading_path TEXT NOT NULL,
        content TEXT NOT NULL,
        char_start INTEGER,
        char_end INTEGER,
        locator TEXT,
        source_sha256 TEXT NOT NULL,
        strategy TEXT NOT NULL
    );
    CREATE INDEX ix_chunks_doc ON chunks(workspace_id, doc_id, ordinal);
    CREATE INDEX ix_chunks_section ON chunks(workspace_id, doc_id, section_id, ordinal);
    CREATE VIRTUAL TABLE chunks_fts USING fts5(
        title, headings, content,
        chunk_id UNINDEXED, doc_id UNINDEXED, workspace_id UNINDEXED,
        tokenize = "unicode61 remove_diacritics 2"
    );
    CREATE TABLE indexed_documents (
        doc_id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL,
        title TEXT NOT NULL,
        version INTEGER NOT NULL,
        source_format TEXT NOT NULL,
        verification TEXT NOT NULL,
        published_at TEXT NOT NULL,
        chunk_count INTEGER NOT NULL
    );
    CREATE TABLE relations (
        workspace_id TEXT NOT NULL,
        src_doc TEXT NOT NULL,
        dst_doc TEXT NOT NULL,
        kind TEXT NOT NULL,
        evidence TEXT NOT NULL,
        PRIMARY KEY (workspace_id, src_doc, dst_doc, kind)
    );
    """,
    # Filtros y trazabilidad (ADR-027): los documentos ya indexados toman los valores por defecto
    # hasta el próximo `wiki reindex`, que los relee de los YAML.
    """
    ALTER TABLE indexed_documents ADD COLUMN classification TEXT NOT NULL DEFAULT 'internal';
    ALTER TABLE indexed_documents ADD COLUMN original_name TEXT NOT NULL DEFAULT '';
    """,
    # Capa de resúmenes generados (ADR-030): se busca aparte y nunca se cita
    """
    CREATE TABLE summaries (
        summary_id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL,
        doc_id TEXT NOT NULL,
        version INTEGER NOT NULL,
        level TEXT NOT NULL,
        group_id TEXT NOT NULL,
        heading_path TEXT NOT NULL,
        text TEXT NOT NULL,
        cited TEXT NOT NULL,
        ordinal INTEGER NOT NULL
    );
    CREATE INDEX ix_summaries_doc ON summaries(workspace_id, doc_id, ordinal);
    CREATE VIRTUAL TABLE summaries_fts USING fts5(
        title, headings, text,
        summary_id UNINDEXED, doc_id UNINDEXED, workspace_id UNINDEXED,
        tokenize = "unicode61 remove_diacritics 2"
    );
    """,
    # Vectores de la búsqueda semántica (ADR-031): derivados, se recalculan con `wiki reindex`
    """
    CREATE TABLE chunk_vectors (
        chunk_id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL,
        doc_id TEXT NOT NULL,
        model TEXT NOT NULL,
        dim INTEGER NOT NULL,
        vector BLOB NOT NULL
    );
    CREATE INDEX ix_vectors_doc ON chunk_vectors(workspace_id, doc_id);
    """,
    # Varias ventanas por fragmento (ADR-031): derivados, `wiki reindex` los recalcula
    """
    DROP TABLE chunk_vectors;
    CREATE TABLE chunk_vectors (
        chunk_id TEXT NOT NULL,
        window INTEGER NOT NULL,
        workspace_id TEXT NOT NULL,
        doc_id TEXT NOT NULL,
        model TEXT NOT NULL,
        dim INTEGER NOT NULL,
        vector BLOB NOT NULL,
        PRIMARY KEY (chunk_id, window)
    );
    CREATE INDEX ix_vectors_doc ON chunk_vectors(workspace_id, doc_id);
    """,
)


def locator_to_json(locator: Locator) -> str:
    return json.dumps({"kind": locator.kind.value, **locator.to_dict()}, ensure_ascii=False)


def locator_from_json(raw: str | None) -> Locator:
    if not raw:
        return Locator(LocatorKind.SECTION)
    data = json.loads(raw)
    return Locator(
        LocatorKind(data.get("kind", "section")),
        pages=tuple(data.get("pages", ())),
        sheets=tuple(data.get("sheets", ())),
        slides=tuple(data.get("slides", ())),
    )


class Fts5SearchIndex:
    """Implementa ``SearchIndex``."""

    def __init__(
        self,
        db: Database,
        weights: tuple[float, float, float] = (2.0, 1.5, 1.0),
        expand: TermExpander | None = None,
        embedder: Embedder | None = None,
        window_chars: int = 0,
        embed_context: bool = False,
    ) -> None:
        self.db = db
        self.weights = weights
        self.expand = expand  # expansión de consulta por raíz (F2-E7); None = términos exactos
        self.embedder = embedder  # búsqueda semántica (ADR-031); None = sin vectores
        self.window_chars = window_chars  # 0 = un vector por fragmento entero
        self.embed_context = embed_context  # antepone «título > sección» a cada ventana (ADR-036)

    # -------------------------------------------------------------- escritura

    def publish(self, document: IndexedDocument, chunks: Sequence[Chunk]) -> None:
        ws, doc_id = document.workspace_id, document.doc_id
        vectors = self._embed_chunks(chunks, document.title)  # fuera de la transacción: es lento
        with self.db.transaction() as conn:
            self._delete(conn, ws, doc_id)
            for chunk in chunks:
                if chunk.doc_id != doc_id:
                    raise ValueError(f"{chunk.chunk_id} no pertenece a {doc_id}")
                conn.execute(
                    "INSERT INTO chunks VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        chunk.chunk_id,
                        ws,
                        doc_id,
                        chunk.version,
                        chunk.ordinal,
                        chunk.section_id,
                        json.dumps(list(chunk.heading_path), ensure_ascii=False),
                        chunk.content,
                        chunk.char_start,
                        chunk.char_end,
                        locator_to_json(chunk.locator),
                        chunk.source_sha256,
                        chunk.strategy,
                    ),
                )
                conn.execute(
                    "INSERT INTO chunks_fts(title, headings, content, chunk_id, doc_id, "
                    "workspace_id) VALUES (?,?,?,?,?,?)",
                    (
                        document.title,
                        " > ".join(chunk.heading_path),
                        chunk.content.replace(IMAGE_PLACEHOLDER, " "),
                        chunk.chunk_id,
                        doc_id,
                        ws,
                    ),
                )
            if vectors:
                conn.executemany(
                    "INSERT INTO chunk_vectors VALUES (?,?,?,?,?,?,?)",
                    [
                        (
                            chunk_id,
                            window,
                            ws,
                            doc_id,
                            self.vector_model,
                            len(vector),
                            array("f", vector).tobytes(),
                        )
                        for (chunk_id, window), vector in vectors
                    ],
                )
            conn.execute(
                "INSERT INTO indexed_documents(doc_id, workspace_id, title, version, "
                "source_format, verification, published_at, chunk_count, classification, "
                "original_name) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    doc_id,
                    ws,
                    document.title,
                    document.version,
                    document.source_format.value,
                    document.verification.value,
                    document.published_at.isoformat(),
                    len(chunks),
                    document.classification.value,
                    document.original_name,
                ),
            )

    def remove(self, workspace_id: str, doc_id: str) -> None:
        with self.db.transaction() as conn:
            self._delete(conn, workspace_id, doc_id)

    @staticmethod
    def _delete(conn: sqlite3.Connection, ws: str, doc_id: str) -> None:
        conn.execute("DELETE FROM chunks_fts WHERE workspace_id=? AND doc_id=?", (ws, doc_id))
        conn.execute("DELETE FROM chunks WHERE workspace_id=? AND doc_id=?", (ws, doc_id))
        conn.execute("DELETE FROM chunk_vectors WHERE workspace_id=? AND doc_id=?", (ws, doc_id))
        conn.execute(
            "DELETE FROM indexed_documents WHERE workspace_id=? AND doc_id=?", (ws, doc_id)
        )
        _delete_summaries(conn, ws, doc_id)  # resúmenes de la versión anterior (ADR-030)

    @property
    def vector_model(self) -> str:
        """Etiqueta de los vectores: modelo, tamaño de ventana y si llevan contexto. Si cambia, los
        vectores viejos dejan de contar y ``wiki reindex`` los recalcula."""
        name = self.embedder.name if self.embedder is not None else ""
        return f"{name}|w{self.window_chars}" + ("|ctx" if self.embed_context else "")

    def _windows(self, content: str) -> list[str]:
        return split_windows(content.replace(IMAGE_PLACEHOLDER, " "), self.window_chars)

    def _embed_chunks(
        self, chunks: Sequence[Chunk], title: str = ""
    ) -> list[tuple[tuple[str, int], list[float]]]:
        """Un vector por ventana, ``((chunk_id, ventana), vector)``. ``[]`` si no hay embedder o
        falla: se publica igual y ``wiki reindex`` completa los vectores (la búsqueda léxica no
        depende de ellos)."""
        if self.embedder is None or not chunks:
            return []
        keys: list[tuple[str, int]] = []
        texts: list[str] = []
        for chunk in chunks:
            context = window_context(title, chunk.heading_path) if self.embed_context else ""
            for number, window in enumerate(self._windows(chunk.content)):
                keys.append((chunk.chunk_id, number))
                texts.append(with_context(window, context))
        if not texts:
            return []
        try:
            vectors = self.embedder.embed_passages(texts)
        except Exception as exc:
            telemetry.emit(
                "index.embed_failed",
                status="infra_error",
                doc_id=chunks[0].doc_id,
                error_type=type(exc).__name__,
                error_code=telemetry.error_code(exc),
            )
            return []
        return list(zip(keys, vectors, strict=True)) if len(vectors) == len(keys) else []

    # -------------------------------------------------------------- vectores (ADR-031)

    def search_vectors(self, query: SearchQuery, vector: Sequence[float]) -> list[SearchHit]:
        if self.embedder is None:
            return []
        import numpy as np

        params: list[object] = [query.workspace_id, self.vector_model]
        doc_filter = _document_filter(query, params)
        sql = f"""
            SELECT v.chunk_id, v.window, v.vector
            FROM chunk_vectors v
            JOIN indexed_documents d ON d.doc_id = v.doc_id
            WHERE v.workspace_id = ? AND v.model = ?{doc_filter}
        """
        with self.db.read() as conn:
            rows = conn.execute(sql, params).fetchall()
        if not rows:
            return []
        matrix = np.vstack([np.frombuffer(r["vector"], dtype=np.float32) for r in rows])
        similarity = matrix @ np.asarray(vector, dtype=np.float32)
        best: dict[str, tuple[float, int]] = {}  # fragmento -> (mejor ventana, su número)
        for row, score in zip(rows, similarity, strict=True):
            current = best.get(row["chunk_id"])
            if current is None or float(score) > current[0]:
                best[row["chunk_id"]] = (float(score), int(row["window"]))
        top = sorted(best.items(), key=lambda item: (-item[1][0], item[0]))[: query.top_k]
        details = self._hit_details([chunk_id for chunk_id, _ in top])
        hits: list[SearchHit] = []
        for chunk_id, (score, window) in top:
            row = details[chunk_id]
            windows = self._windows(row["content"])
            snippet = windows[window] if window < len(windows) else row["content"]
            hits.append(
                SearchHit(
                    chunk_id=chunk_id,
                    doc_id=row["doc_id"],
                    title=row["title"],
                    heading_path=tuple(json.loads(row["heading_path"])),
                    snippet=_plain_snippet(snippet),
                    score=round(score, 6),
                    locator=locator_from_json(row["locator"]),
                    verification=Verification(row["verification"]),
                    section_id=row["section_id"],
                    original_name=row["original_name"],
                )
            )
        return hits

    def _hit_details(self, chunk_ids: Sequence[str]) -> dict[str, sqlite3.Row]:
        if not chunk_ids:
            return {}
        sql = f"""
            SELECT c.chunk_id, c.doc_id, c.heading_path, c.locator, c.section_id, c.content,
                   d.title, d.verification, d.original_name
            FROM chunks c JOIN indexed_documents d ON d.doc_id = c.doc_id
            WHERE c.chunk_id IN ({",".join("?" * len(chunk_ids))})
        """
        with self.db.read() as conn:
            return {r["chunk_id"]: r for r in conn.execute(sql, list(chunk_ids)).fetchall()}

    def missing_vectors(self, workspace_id: str) -> int:
        if self.embedder is None:
            return 0
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM chunks c WHERE c.workspace_id = ? AND NOT EXISTS ("
                "SELECT 1 FROM chunk_vectors v WHERE v.chunk_id = c.chunk_id AND v.model = ?)",
                (workspace_id, self.vector_model),
            ).fetchone()
        return int(row[0])

    # -------------------------------------------------------------- resúmenes (ADR-030)

    def publish_summaries(
        self, workspace_id: str, doc_id: str, version: int, summaries: Sequence[SummaryHit]
    ) -> None:
        with self.db.transaction() as conn:
            _delete_summaries(conn, workspace_id, doc_id)
            for ordinal, item in enumerate(summaries):
                summary_id = f"{doc_id}@v{version}#{item.group_id}"
                conn.execute(
                    "INSERT INTO summaries VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        summary_id,
                        workspace_id,
                        doc_id,
                        version,
                        item.level,
                        item.group_id,
                        json.dumps(list(item.heading_path), ensure_ascii=False),
                        item.text,
                        json.dumps(list(item.cited)),
                        ordinal,
                    ),
                )
                conn.execute(
                    "INSERT INTO summaries_fts(title, headings, text, summary_id, doc_id, "
                    "workspace_id) VALUES (?,?,?,?,?,?)",
                    (
                        item.title,
                        " > ".join(item.heading_path),
                        item.text,
                        summary_id,
                        doc_id,
                        workspace_id,
                    ),
                )

    def remove_summaries(self, workspace_id: str, doc_id: str) -> None:
        with self.db.transaction() as conn:
            _delete_summaries(conn, workspace_id, doc_id)

    def search_summaries(self, query: SearchQuery) -> list[SummaryHit]:
        expression = sanitize_fts_query(query.text, query.mode, self.expand)
        if expression is None:
            return []
        hits = self._search_summaries(query, expression, self.weights)
        if len(hits) > 1 and _flat(hits) and self.weights[:2] != (0.0, 0.0):  # ADR-029
            return self._search_summaries(query, expression, (0.0, 0.0, self.weights[2]))
        return hits

    def _search_summaries(
        self, query: SearchQuery, expression: str, weights: tuple[float, float, float]
    ) -> list[SummaryHit]:
        params: list[object] = [*weights, expression, query.workspace_id]
        doc_filter = ""
        if query.doc_ids:
            doc_filter = f" AND f.doc_id IN ({','.join('?' * len(query.doc_ids))})"
            params += list(query.doc_ids)
        params.append(query.top_k)
        sql = f"""
            SELECT s.*, d.title, bm25(summaries_fts, ?, ?, ?, 0, 0, 0) AS rank
            FROM summaries_fts f
            JOIN summaries s ON s.summary_id = f.summary_id
            JOIN indexed_documents d ON d.doc_id = s.doc_id AND d.workspace_id = s.workspace_id
            WHERE summaries_fts MATCH ? AND f.workspace_id = ?{doc_filter}
            ORDER BY rank, s.doc_id, s.ordinal
            LIMIT ?
        """
        with self.db.read() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [_summary(r, score=round(-float(r["rank"]), 6)) for r in rows]

    def document_summaries(self, workspace_id: str, doc_id: str) -> list[SummaryHit]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT s.*, d.title FROM summaries s JOIN indexed_documents d "
                "ON d.doc_id = s.doc_id AND d.workspace_id = s.workspace_id "
                "WHERE s.workspace_id=? AND s.doc_id=? ORDER BY s.ordinal",
                (workspace_id, doc_id),
            ).fetchall()
        return [_summary(r, score=0.0) for r in rows]

    # -------------------------------------------------------------- lectura

    def search(self, query: SearchQuery) -> list[SearchHit]:
        expression = sanitize_fts_query(query.text, query.mode, self.expand)
        if expression is None:
            return []
        hits = self._search(query, expression, self.weights)
        # Consulta "ciega" (temas-v1, ADR-029): si todos los candidatos empatan, los términos solo
        # aparecían en el título/encabezados que comparten todos los fragmentos ("¿qué es el quinto
        # sello?" en el documento El Quinto Sello). Se repite puntuando solo el contenido.
        if len(hits) > 1 and _flat(hits) and self.weights[:2] != (0.0, 0.0):
            return self._search(query, expression, (0.0, 0.0, self.weights[2]))
        return hits

    def _search(
        self, query: SearchQuery, expression: str, weights: tuple[float, float, float]
    ) -> list[SearchHit]:
        w_title, w_headings, w_content = weights
        params: list[object] = [w_title, w_headings, w_content, expression, query.workspace_id]
        doc_filter = _document_filter(query, params, doc_column="f.doc_id")
        params.append(query.top_k)
        sql = f"""
            SELECT f.chunk_id, f.doc_id, d.title, c.heading_path, c.locator, d.verification,
                   c.section_id, d.original_name,
                   bm25(chunks_fts, ?, ?, ?, 0, 0, 0) AS rank,
                   snippet(chunks_fts, 2, '[', ']', ' … ', 24) AS snip
            FROM chunks_fts f
            JOIN chunks c ON c.chunk_id = f.chunk_id
            JOIN indexed_documents d ON d.doc_id = f.doc_id
            WHERE chunks_fts MATCH ? AND f.workspace_id = ?{doc_filter}
            ORDER BY rank, f.chunk_id
            LIMIT ?
        """
        with self.db.read() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            SearchHit(
                chunk_id=r["chunk_id"],
                doc_id=r["doc_id"],
                title=r["title"],
                heading_path=tuple(json.loads(r["heading_path"])),
                snippet=r["snip"],
                score=round(-float(r["rank"]), 6),
                locator=locator_from_json(r["locator"]),
                verification=Verification(r["verification"]),
                section_id=r["section_id"],
                original_name=r["original_name"],
            )
            for r in rows
        ]

    def get_chunks(self, workspace_id: str, chunk_ids: Sequence[str]) -> list[Chunk]:
        if not chunk_ids:
            return []
        marks = ",".join("?" * len(chunk_ids))
        with self.db.read() as conn:
            rows = conn.execute(
                f"SELECT * FROM chunks WHERE workspace_id=? AND chunk_id IN ({marks}) "
                "ORDER BY doc_id, ordinal",
                (workspace_id, *chunk_ids),
            ).fetchall()
        return [_chunk(r) for r in rows]

    def get_section(self, workspace_id: str, doc_id: str, section_id: str) -> Section | None:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM chunks WHERE workspace_id=? AND doc_id=? AND section_id=? "
                "ORDER BY ordinal",
                (workspace_id, doc_id, section_id),
            ).fetchall()
        if not rows:
            return None
        chunks = [_chunk(r) for r in rows]
        return Section(
            doc_id=doc_id,
            version=chunks[0].version,
            section_id=section_id,
            heading_path=chunks[0].heading_path,
            content="\n\n".join(c.content for c in chunks),
            chunk_ids=tuple(c.chunk_id for c in chunks),
            locator=_merge_locators([c.locator for c in chunks]),
        )

    def list_documents(self, workspace_id: str) -> list[IndexedDocument]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM indexed_documents WHERE workspace_id=? ORDER BY doc_id",
                (workspace_id,),
            ).fetchall()
        return [
            IndexedDocument(
                doc_id=r["doc_id"],
                workspace_id=r["workspace_id"],
                title=r["title"],
                version=r["version"],
                source_format=SourceFormat(r["source_format"]),
                verification=Verification(r["verification"]),
                published_at=datetime.fromisoformat(r["published_at"]),
                chunk_count=r["chunk_count"],
                classification=Classification(r["classification"]),
                original_name=r["original_name"],
            )
            for r in rows
        ]

    def count_documents(self, workspace_id: str) -> int:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT count(*) FROM indexed_documents WHERE workspace_id=?", (workspace_id,)
            ).fetchone()
        return int(row[0])

    def document_outline(self, workspace_id: str, doc_id: str) -> list[tuple[str, tuple[str, ...]]]:
        """``(section_id, heading_path)`` de cada sección indexada, en orden."""
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT section_id, heading_path FROM chunks WHERE workspace_id=? AND doc_id=? "
                "GROUP BY section_id ORDER BY min(ordinal)",
                (workspace_id, doc_id),
            ).fetchall()
        return [(r["section_id"], tuple(json.loads(r["heading_path"]))) for r in rows]


def _document_filter(
    query: SearchQuery, params: list[object], *, doc_column: str = "v.doc_id"
) -> str:
    """Condiciones SQL de los filtros por documento; añade sus valores a ``params``."""
    sql = ""
    for column, values in (
        (doc_column, list(query.doc_ids)),
        ("d.source_format", [v.value for v in query.formats]),
        ("d.classification", [v.value for v in query.classifications]),
    ):
        if values:
            sql += f" AND {column} IN ({','.join('?' * len(values))})"
            params += values
    # julianday() normaliza el desfase horario del ISO 8601 guardado
    if query.published_after is not None:
        sql += " AND julianday(d.published_at) >= julianday(?)"
        params.append(query.published_after.isoformat())
    if query.published_before is not None:
        sql += " AND julianday(d.published_at) < julianday(?)"
        params.append(query.published_before.isoformat())
    return sql


def _plain_snippet(content: str, limit: int = 200) -> str:
    """Inicio del fragmento, para los resultados que solo vienen de la búsqueda semántica."""
    text = " ".join(content.replace(IMAGE_PLACEHOLDER, " ").split())
    return text if len(text) <= limit else text[:limit].rstrip() + " …"


def _delete_summaries(conn: sqlite3.Connection, ws: str, doc_id: str) -> None:
    conn.execute("DELETE FROM summaries_fts WHERE workspace_id=? AND doc_id=?", (ws, doc_id))
    conn.execute("DELETE FROM summaries WHERE workspace_id=? AND doc_id=?", (ws, doc_id))


def _summary(row: sqlite3.Row, *, score: float) -> SummaryHit:
    return SummaryHit(
        doc_id=row["doc_id"],
        title=row["title"],
        level=row["level"],
        group_id=row["group_id"],
        heading_path=tuple(json.loads(row["heading_path"])),
        text=row["text"],
        cited=tuple(json.loads(row["cited"])),
        score=score,
    )


def _flat(hits: Sequence[SearchHit | SummaryHit], tolerance: float = 1e-4) -> bool:
    """Todos los puntajes iguales: BM25 no distingue ningún candidato de otro."""
    scores = [h.score for h in hits]
    return max(scores) - min(scores) <= tolerance


def _chunk(row: sqlite3.Row) -> Chunk:
    return Chunk(
        doc_id=row["doc_id"],
        version=row["version"],
        ordinal=row["ordinal"],
        section_id=row["section_id"],
        heading_path=tuple(json.loads(row["heading_path"])),
        content=row["content"],
        char_start=row["char_start"],
        char_end=row["char_end"],
        locator=locator_from_json(row["locator"]),
        source_sha256=row["source_sha256"],
        strategy=row["strategy"],
    )


def _merge_locators(locators: Sequence[Locator]) -> Locator:
    kinds = {loc.kind for loc in locators}
    if kinds == {LocatorKind.PAGES}:
        return Locator(
            LocatorKind.PAGES, pages=tuple(sorted({p for loc in locators for p in loc.pages}))
        )
    if kinds == {LocatorKind.SLIDES}:
        return Locator(
            LocatorKind.SLIDES, slides=tuple(sorted({s for loc in locators for s in loc.slides}))
        )
    if kinds == {LocatorKind.SHEETS}:
        sheets = tuple(dict.fromkeys(s for loc in locators for s in loc.sheets))
        return Locator(LocatorKind.SHEETS, sheets=sheets)
    return Locator(LocatorKind.SECTION)
