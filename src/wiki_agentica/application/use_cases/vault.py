"""Bóveda Obsidian de un workspace (F2-E3, ADR-021).

Regenera, para cada documento publicado, el *front matter* y los bloques ``wiki:*`` de su página sin
tocar el cuerpo canónico; copia las propiedades del usuario al *sidecar* (``user:``) y regenera
``index.md`` (MOC) con las notas humanas y los enlaces rotos. Idempotente.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from posixpath import dirname, join, normpath
from typing import Any

from wiki_agentica.application.ports import CorpusStore, MetadataStore, RelationStore
from wiki_agentica.domain.relations import LEXICAL_SIMILARITY
from wiki_agentica.domain.vault import (
    RelatedLink,
    relative_link,
    render_header,
    render_related,
    system_properties,
)
from wiki_agentica.domain.wiki import BrokenLink, WikiEntry, markdown_links, render_index


@dataclass(frozen=True, slots=True)
class VaultReport:
    pages: int = 0
    written: int = 0
    skipped: tuple[tuple[str, str], ...] = ()  # (doc_id, motivo)
    restored: tuple[tuple[str, tuple[str, ...]], ...] = ()  # (doc_id, claves del sistema)
    warnings: tuple[str, ...] = ()
    notes: int = 0
    broken_links: tuple[BrokenLink, ...] = field(default=())


def _published(metadata: MetadataStore, workspace_id: str) -> list[dict[str, Any]]:
    return [
        m
        for m in metadata.list_all(workspace_id)
        if m.get("publication", {}).get("status") == "published"
    ]


def refresh_vault(
    workspace_id: str,
    corpus: CorpusStore,
    metadata: MetadataStore,
    relations: RelationStore,
    chunk_counts: dict[str, int] | None = None,
) -> VaultReport:
    metas = _published(metadata, workspace_id)
    titles = {m["id"]: m["title"] for m in metas}
    ws_root = f"workspaces/{workspace_id}"
    written = 0
    skipped: list[tuple[str, str]] = []
    restored: list[tuple[str, tuple[str, ...]]] = []
    warnings: list[str] = []
    entries: list[WikiEntry] = []
    # La similitud léxica se guarda en un solo sentido (la calcula el documento nuevo); en la
    # bóveda se muestra en ambos para que la navegación sea simétrica.
    neighbours: dict[str, dict[tuple[str, str], RelatedLink]] = {m["id"]: {} for m in metas}
    for doc_id in neighbours:
        for r in (
            *relations.related(workspace_id, doc_id),
            *relations.backlinks(workspace_id, doc_id),
        ):
            if r.dst_doc not in titles or r.dst_doc == doc_id:
                continue
            neighbours[doc_id][(r.dst_doc, r.kind)] = RelatedLink(
                r.dst_doc, titles[r.dst_doc], r.kind
            )
            if r.kind == LEXICAL_SIMILARITY:
                neighbours[r.dst_doc][(doc_id, r.kind)] = RelatedLink(
                    doc_id, titles[doc_id], r.kind
                )
    for meta in sorted(metas, key=lambda m: m["id"]):
        doc_id = meta["id"]
        content_file = meta["content"]["file"]
        source_link = relative_link(dirname(content_file), meta["source"]["file"])
        publication = meta.get("publication", {})
        links = list(neighbours[doc_id].values())
        result = corpus.write_page(
            workspace_id,
            doc_id,
            system_properties(meta, source_link),
            render_header(
                meta["source"]["original_name"],
                source_link,
                meta["version"]["number"],
                publication.get("verification", "unverified"),
            ),
            render_related(links),
            meta["content"]["sha256"],
        )
        written += int(result.written)
        version = meta["version"]["number"]
        if (
            not result.skipped_reason
            and corpus.read_snapshot(workspace_id, doc_id, version) is None
        ):
            # documentos publicados antes de F2-E4: su cuerpo intacto pasa a ser la base de edición
            corpus.write_snapshot(workspace_id, doc_id, version, corpus.read_body(content_file))
        if result.skipped_reason:
            skipped.append((doc_id, result.skipped_reason))
        if result.restored_keys:
            restored.append((doc_id, result.restored_keys))
        warnings += [f"{doc_id}: {w}" for w in result.warnings]
        if not result.skipped_reason and result.user_properties != (meta.get("user") or {}):
            metadata.write(workspace_id, doc_id, {**meta, "user": result.user_properties})
        entries.append(
            WikiEntry(
                doc_id,
                meta["title"],
                meta["source"]["format"],
                datetime.fromisoformat(publication["published_at"]),
                publication.get("verification") == "verified",
                (chunk_counts or {}).get(doc_id, meta.get("chunking", {}).get("chunk_count", 0)),
                relative_link(ws_root, meta["source"]["file"]),
            )
        )
    notes = corpus.list_notes(workspace_id)
    broken = tuple(_broken_links(corpus, ws_root, notes))
    corpus.write_index_page(workspace_id, render_index(workspace_id, entries, notes, broken))
    return VaultReport(
        len(metas), written, tuple(skipped), tuple(restored), tuple(warnings), len(notes), broken
    )


def _broken_links(corpus: CorpusStore, ws_root: str, notes: list[str]) -> list[BrokenLink]:
    """Enlaces ``.md`` relativos de las notas humanas que no apuntan a ningún archivo."""
    out: list[BrokenLink] = []
    for note in notes:
        text = corpus.read_text(join(ws_root, note))
        for target in markdown_links(text):
            resolved = normpath(join(ws_root, dirname(note), target))
            if not resolved.startswith(ws_root + "/") or not corpus.exists(resolved):
                out.append(BrokenLink(note, target))
    return out
