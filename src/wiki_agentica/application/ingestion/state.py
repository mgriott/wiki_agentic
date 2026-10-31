"""Estado del grafo de ingesta (§11.2): rutas y resúmenes, nunca binarios ni textos grandes."""

from __future__ import annotations

from typing import Any, Literal, TypedDict


class IngestionState(TypedDict, total=False):
    job_id: str
    workspace_id: str
    staging_path: str
    original_name: str
    replaces_doc_id: str | None
    expect_sha256: str | None
    kind: str  # "upload" | "edit" (F2-E4)
    requested_classification: str | None  # la pedida al subir (ADR-027)
    edit: dict[str, Any] | None  # procedencia de una edición manual: versión previa, diff
    # register
    sha256: str
    size_bytes: int
    detected_format: str
    mime: str
    doc_id: str
    version: int
    supersedes: int | None
    classification: str  # la efectiva: pedida, heredada de la versión previa o por defecto
    outcome: Literal["continue", "end"]
    # convert
    conversion: dict[str, Any]
    raw_markdown_path: str
    docling_json_path: str | None
    # normalize
    markdown_path: str
    page_starts: list[int] | None
    normalization_ops: list[str]
    title: str
    language: dict[str, Any]
    # extract_reference / validate
    reference: dict[str, Any]
    structural: dict[str, Any]
    fidelity: dict[str, Any]
    decision: Literal["pass", "review", "quarantine"]
    validation_status: str
    verification: str
    reasons: list[str]
    report_path: str
    review: dict[str, Any] | None
    # commit / chunk / index / publish
    source_path: str
    content_path: str
    artifact_path: str | None
    metadata_path: str
    commit_errors: list[str]
    chunks_path: str
    chunks_count: int
    errors: list[str]
    warnings: list[str]
