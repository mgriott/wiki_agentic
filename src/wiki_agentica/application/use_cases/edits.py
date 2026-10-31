"""Detección de ediciones manuales en la bóveda (F2-E4, ADR-022).

No hay *watcher*: se compara el hash del cuerpo de cada página publicada con ``content.sha256``. Es
barato, cubre igual las ediciones hechas con el servidor apagado (reconciliación) y no agrega
dependencias. El worker lo ejecuta periódicamente y ``wiki sync`` a demanda. Nunca escribe en la
página: solo encola un trabajo de edición en la cola secuencial del workspace.
"""

from __future__ import annotations

from dataclasses import dataclass

from wiki_agentica.application.ports import CorpusStore, JobRepository, MetadataStore

EDIT_JOB_KIND = "edit"


@dataclass(frozen=True, slots=True)
class EditCandidate:
    doc_id: str
    body_sha256: str
    content_path: str
    source_path: str
    original_name: str


@dataclass(frozen=True, slots=True)
class EditScan:
    candidates: tuple[EditCandidate, ...] = ()
    already_queued: tuple[str, ...] = ()  # doc_id con un trabajo para ese mismo cuerpo
    source_alerts: tuple[str, ...] = ()  # originales cuyo hash cambió (nunca se reescriben)


def scan_edits(
    workspace_id: str, corpus: CorpusStore, metadata: MetadataStore, jobs: JobRepository
) -> EditScan:
    known = {
        (j.replaces_doc_id, j.expect_sha256)
        for j in jobs.list_by_workspace(workspace_id, limit=10_000)
        if j.kind == EDIT_JOB_KIND
    }
    candidates: list[EditCandidate] = []
    queued: list[str] = []
    alerts: list[str] = []
    for meta in sorted(metadata.list_all(workspace_id), key=lambda m: m["id"]):
        if meta.get("publication", {}).get("status") != "published":
            continue
        doc_id = meta["id"]
        source = meta["source"]["file"]
        if corpus.exists(source) and corpus.sha256(source) != meta["source"]["sha256"]:
            alerts.append(f"{doc_id}: el original {source} cambió de hash; no se toca")
        content = meta["content"]["file"]
        if not corpus.exists(content):
            continue
        body_sha = corpus.body_sha256(content)
        if body_sha == meta["content"]["sha256"]:
            continue
        if (doc_id, body_sha) in known:
            queued.append(doc_id)
            continue
        candidates.append(
            EditCandidate(doc_id, body_sha, content, source, meta["source"]["original_name"])
        )
    return EditScan(tuple(candidates), tuple(queued), tuple(alerts))
