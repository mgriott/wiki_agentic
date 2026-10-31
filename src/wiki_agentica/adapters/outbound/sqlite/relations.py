"""Relaciones entre documentos en ``index.sqlite`` (derivadas, como el resto del índice)."""

from __future__ import annotations

from collections.abc import Sequence

from wiki_agentica.adapters.outbound.sqlite.connection import Database
from wiki_agentica.domain.models import Relation
from wiki_agentica.domain.relations import BACKLINK


class SqliteRelationStore:
    """Implementa ``RelationStore``."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def replace_for(self, workspace_id: str, src_doc: str, relations: Sequence[Relation]) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "DELETE FROM relations WHERE workspace_id=? AND src_doc=?", (workspace_id, src_doc)
            )
            conn.executemany(
                "INSERT OR REPLACE INTO relations VALUES (?,?,?,?,?)",
                [(workspace_id, r.src_doc, r.dst_doc, r.kind, r.evidence) for r in relations],
            )

    def related(self, workspace_id: str, doc_id: str) -> list[Relation]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM relations WHERE workspace_id=? AND src_doc=? ORDER BY kind, dst_doc",
                (workspace_id, doc_id),
            ).fetchall()
        return [Relation(r["src_doc"], r["dst_doc"], r["kind"], r["evidence"]) for r in rows]

    def backlinks(self, workspace_id: str, doc_id: str) -> list[Relation]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM relations WHERE workspace_id=? AND dst_doc=? "
                "AND kind='explicit_link' ORDER BY src_doc",
                (workspace_id, doc_id),
            ).fetchall()
        return [Relation(r["dst_doc"], r["src_doc"], BACKLINK, r["evidence"]) for r in rows]

    def orphans(self, workspace_id: str) -> list[str]:
        """Documentos indexados sin enlaces explícitos entrantes ni salientes."""
        with self.db.read() as conn:
            rows = conn.execute(
                """SELECT d.doc_id FROM indexed_documents d
                   WHERE d.workspace_id = ? AND NOT EXISTS (
                     SELECT 1 FROM relations r WHERE r.workspace_id = d.workspace_id
                     AND r.kind = 'explicit_link'
                     AND (r.src_doc = d.doc_id OR r.dst_doc = d.doc_id))
                   ORDER BY d.doc_id""",
                (workspace_id,),
            ).fetchall()
        return [r["doc_id"] for r in rows]
