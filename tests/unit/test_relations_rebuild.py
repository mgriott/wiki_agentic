"""Relaciones recalculadas con el corpus completo (reindex): un documento ingerido antes queda
conectado con los que llegaron después."""

from __future__ import annotations

from datetime import UTC, datetime

from tests.fakes.stores import (
    InMemoryCorpusStore,
    InMemoryMetadataStore,
    InMemoryRelationStore,
    InMemorySearchIndex,
)
from wiki_agentica.application.ports.search import IndexedDocument
from wiki_agentica.application.use_cases.relations import document_relations, rebuild_relations
from wiki_agentica.domain.models import Chunk, Locator
from wiki_agentica.domain.relations import EXPLICIT_LINK
from wiki_agentica.domain.states import LocatorKind, SourceFormat, Verification

NOW = datetime(2026, 10, 15, tzinfo=UTC)
WS = "default"


def _publish(
    index: InMemorySearchIndex,
    corpus: InMemoryCorpusStore,
    metadata: InMemoryMetadataStore,
    doc_id: str,
    title: str,
    body: str,
    *,
    status: str = "published",
) -> None:
    path = corpus.write_markdown(WS, doc_id, body)
    metadata.write(
        WS,
        doc_id,
        {
            "id": doc_id,
            "title": title,
            "content": {"file": path},
            "publication": {"status": status},
        },
    )
    if status == "published":
        chunk = Chunk(
            doc_id,
            1,
            0,
            "s0001",
            (title,),
            body,
            0,
            len(body),
            Locator(LocatorKind.SECTION),
            "a" * 64,
        )
        index.publish(
            IndexedDocument(
                doc_id, WS, title, 1, SourceFormat.MARKDOWN, Verification.VERIFIED, NOW, 1
            ),
            [chunk],
        )


def test_link_to_a_later_document_appears_after_rebuild() -> None:
    index, corpus = InMemorySearchIndex(), InMemoryCorpusStore()
    metadata, relations = InMemoryMetadataStore(), InMemoryRelationStore()
    _publish(
        index, corpus, metadata, "DOC-000001", "Manual de compras", "Ver [[Plan de logística]].\n"
    )
    # al ingerirse, el destino aún no existía: sin relación explícita
    early = document_relations(
        index,
        WS,
        "DOC-000001",
        "Manual de compras",
        "Ver [[Plan de logística]].\n",
        ["Manual de compras"],
    )
    assert not [r for r in early if r.kind == EXPLICIT_LINK]
    _publish(index, corpus, metadata, "DOC-000002", "Plan de logística", "Rutas y costes.\n")
    _publish(
        index, corpus, metadata, "DOC-000003", "Borrador", "[[DOC-000001]]\n", status="quarantined"
    )

    assert rebuild_relations(WS, metadata, corpus, index, relations) == 2  # solo publicados
    linked = [r for r in relations.related(WS, "DOC-000001") if r.kind == EXPLICIT_LINK]
    assert [r.dst_doc for r in linked] == ["DOC-000002"]
    assert [
        r.src_doc for r in relations.backlinks(WS, "DOC-000002") if r.kind == EXPLICIT_LINK
    ] == ["DOC-000001"]
