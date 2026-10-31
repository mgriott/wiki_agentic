"""Relaciones de un documento con el resto del workspace (§15.2), compartidas por la ingesta y
``reindex``: enlaces explícitos (Markdown y wikilinks) y vecinos por similitud léxica BM25."""

from __future__ import annotations

from collections.abc import Iterable

from wiki_agentica.application.ports import CorpusStore, MetadataStore, RelationStore, SearchIndex
from wiki_agentica.application.ports.search import SearchQuery
from wiki_agentica.domain.models import Relation
from wiki_agentica.domain.relations import (
    explicit_links,
    lexical_neighbours,
    similarity_query,
    title_key,
)
from wiki_agentica.domain.states import PublicationStatus


def document_relations(
    index: SearchIndex,
    workspace_id: str,
    doc_id: str,
    title: str,
    markdown: str,
    headings: Iterable[str],
) -> list[Relation]:
    documents = index.list_documents(workspace_id)
    known = {d.doc_id for d in documents}
    titles = {title_key(d.title): d.doc_id for d in sorted(documents, key=lambda d: d.doc_id)}
    links = explicit_links(doc_id, markdown, known, titles)
    query = similarity_query(title, dict.fromkeys(headings))
    hits = index.search(SearchQuery(workspace_id, query, top_k=30)) if query else []
    return links + lexical_neighbours(doc_id, hits)


def rebuild_relations(
    workspace_id: str,
    metadata: MetadataStore,
    corpus: CorpusStore,
    index: SearchIndex,
    relations: RelationStore,
) -> int:
    """Recalcula las relaciones de todos los documentos publicados con el índice completo: así un
    documento ingerido antes queda conectado con los que llegaron después. Devuelve cuántos."""
    count = 0
    indexed = {d.doc_id for d in index.list_documents(workspace_id)}
    for meta in metadata.list_all(workspace_id):
        doc_id = meta["id"]
        published = meta.get("publication", {}).get("status") == PublicationStatus.PUBLISHED.value
        if not published or doc_id not in indexed:
            continue
        markdown = corpus.read_body(meta["content"]["file"])
        headings = (h for _sid, path in index.document_outline(workspace_id, doc_id) for h in path)
        relations.replace_for(
            workspace_id,
            doc_id,
            document_relations(index, workspace_id, doc_id, meta["title"], markdown, headings),
        )
        count += 1
    return count
