from __future__ import annotations

import copy
from typing import Any

import pytest

from wiki_agentica.domain.metadata import layout_errors, schema_errors

SHA = "152f937573b4008198952f2b71492c20a8b05a95bc4a401d132e768c269fa79b"
MD_SHA = "b" * 64

VALID: dict[str, Any] = {
    "schema_version": 1,
    "id": "DOC-000001",
    "workspace": "default",
    "title": "Rapture",
    "version": {"number": 1, "sha256": SHA, "supersedes": None},
    "source": {
        "file": "workspaces/default/sources/DOC-000001/152f937573b4__Rapture.pdf",
        "original_name": "Rapture.pdf",
        "format": "pdf",
        "mime": "application/pdf",
        "sha256": SHA,
        "size_bytes": 169882,
        "pages": 45,
    },
    "content": {
        "file": "workspaces/default/knowledge/DOC-000001.md",
        "format": "markdown",
        "sha256": MD_SHA,
        "chars": 1,
        "words": 1,
        "language": "es",
        "language_method": "heuristic",
        "normalization": [],
    },
    "ingestion": {
        "tool": "docling-serve",
        "endpoint": "/v1/convert/file/async",
        "options": {},
        "submitted_at": "2026-10-15T16:10:02-03:00",
        "converted_at": "2026-10-15T16:11:01-03:00",
        "docling_status": "success",
    },
    "validation": {
        "status": "passed",
        "structural": {},
        "fidelity": {"method": "reference-coverage-v1", "verifiable": True},
        "errors": [],
        "warnings": [],
    },
    "review": None,
    "chunking": {"strategy": "markdown-headings-v1", "max_chars": 1800, "chunk_count": 73},
    "publication": {
        "status": "published",
        "published_at": "2026-10-15T16:12:00-03:00",
        "approved_by": "auto",
        "verification": "verified",
    },
}


def _with(path: str, value: Any) -> dict[str, Any]:
    meta = copy.deepcopy(VALID)
    target = meta
    *parents, leaf = path.split(".")
    for key in parents:
        target = target[key]
    target[leaf] = value
    return meta


def test_valid_metadata() -> None:
    assert schema_errors(VALID) == []


@pytest.mark.parametrize(
    ("path", "value", "fragment"),
    [
        ("schema_version", 2, "schema_version"),
        ("id", "DOC-1", "id inválido"),
        ("title", " ", "title"),
        ("source.sha256", "abc", "source.sha256"),
        ("version.sha256", MD_SHA, "distinto"),
        ("version.number", 0, "version.number"),
        ("validation.status", "ok", "validation.status"),
        ("publication.status", "live", "publication.status"),
        ("publication.verification", "maybe", "verification"),
        ("publication.published_at", None, "published_at"),
        ("chunking", None, "chunking"),
        ("content", None, "content: grupo"),
        ("review", {"reviewer": "ana"}, "review"),
        ("source.format", "ole", "source.format"),
        ("source.format", "exe", "source.format"),
        ("content.format", "html", "content.format"),
    ],
)
def test_invalid_metadata(path: str, value: Any, fragment: str) -> None:
    errors = schema_errors(_with(path, value))
    assert any(fragment in e for e in errors), errors


def test_publication_requires_approval() -> None:
    pending = _with("validation.status", "needs_review")
    assert any("sin validación aprobada" in e for e in schema_errors(pending))
    pending["review"] = {"reviewer": "ana", "decision": "approve", "at": "2026-10-15T17:00"}
    assert schema_errors(pending) == []
    provisional = _with("validation.status", "needs_review")
    provisional["publication"]["verification"] = "unverified"
    assert schema_errors(provisional) == []


def test_failed_validation_only_quarantined() -> None:
    meta = _with("validation.status", "failed")
    assert any("quarantined" in e for e in schema_errors(meta))
    meta["publication"]["status"] = "quarantined"
    assert schema_errors(meta) == []


def test_layout_matches_corpus_structure() -> None:
    assert layout_errors(VALID, "DOC-000001.yaml") == []
    assert "no corresponde" in layout_errors(VALID, "DOC-000002.yaml")[0]
    moved = _with("content.file", "workspaces/default/knowledge/otro.md")
    assert "content.file" in layout_errors(moved, "DOC-000001.yaml")[0]
    wrong_sha = _with("source.file", "workspaces/default/sources/DOC-000001/000000000000__x.pdf")
    assert "source.file" in layout_errors(wrong_sha, "DOC-000001.yaml")[0]
    mixed = _with("content.file", "workspaces/otro/knowledge/DOC-000001.md")
    assert "varios workspaces" in layout_errors(mixed, "DOC-000001.yaml")[-1]
    artifact = _with(
        "ingestion.artifact", "workspaces/default/artifacts/DOC-000001/152f937573b4.docling.json"
    )
    assert layout_errors(artifact, "DOC-000001.yaml") == []
