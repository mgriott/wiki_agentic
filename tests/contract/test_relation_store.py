from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from wiki_agentica.adapters.outbound.sqlite.connection import Database
from wiki_agentica.adapters.outbound.sqlite.fts_index import MIGRATIONS, Fts5SearchIndex
from wiki_agentica.adapters.outbound.sqlite.relations import SqliteRelationStore
from wiki_agentica.application.ports import RelationStore
from wiki_agentica.application.ports.search import IndexedDocument
from wiki_agentica.domain.models import Relation
from wiki_agentica.domain.states import SourceFormat, Verification

NOW = datetime(2026, 10, 15, tzinfo=UTC)


def test_relations_backlinks_and_orphans(tmp_path: Path) -> None:
    db = Database(tmp_path / "i.sqlite", MIGRATIONS)
    index = Fts5SearchIndex(db)
    for doc in ("DOC-000001", "DOC-000002", "DOC-000003"):
        index.publish(
            IndexedDocument(
                doc, "default", doc, 1, SourceFormat.PDF, Verification.VERIFIED, NOW, 0
            ),
            [],
        )
    store = SqliteRelationStore(db)
    assert isinstance(store, RelationStore)
    store.replace_for(
        "default",
        "DOC-000001",
        [
            Relation("DOC-000001", "DOC-000002", "explicit_link", "[x](DOC-000002.md)"),
            Relation("DOC-000001", "DOC-000003", "lexical_similarity", "bm25=1.0"),
        ],
    )
    assert [r.dst_doc for r in store.related("default", "DOC-000001")] == [
        "DOC-000002",
        "DOC-000003",
    ]
    back = store.backlinks("default", "DOC-000002")
    assert [(r.src_doc, r.dst_doc, r.kind) for r in back] == [
        ("DOC-000002", "DOC-000001", "backlink")
    ]
    assert store.orphans("default") == ["DOC-000003"]  # la similitud léxica no cuenta
    store.replace_for("default", "DOC-000001", [])  # reemplazo completo
    assert store.related("default", "DOC-000001") == []
    assert store.orphans("default") == ["DOC-000001", "DOC-000002", "DOC-000003"]
