"""Construcción del YAML canónico (§14) a partir del estado del grafo."""

from __future__ import annotations

from typing import Any

from wiki_agentica.application.ingestion.state import IngestionState
from wiki_agentica.domain.metadata import SCHEMA_VERSION
from wiki_agentica.domain.states import PublicationStatus


def build_metadata(
    state: IngestionState,
    *,
    source_path: str,
    content_path: str,
    content_sha256: str,
    content_chars: int,
    content_words: int,
    artifact_path: str | None,
    validated_at: str,
    publication: PublicationStatus,
) -> dict[str, Any]:
    conversion = state["conversion"]
    edit = state.get("edit")
    structural = state.get("structural", {})
    fidelity = state.get("fidelity", {})
    pages = state.get("page_starts")
    extra = {"edit": edit} if edit else {}
    return extra | {
        "schema_version": SCHEMA_VERSION,
        "id": state["doc_id"],
        "workspace": state["workspace_id"],
        "title": state["title"],
        "version": {
            "number": state["version"],
            "sha256": state["sha256"],
            "supersedes": state.get("supersedes"),
        },
        "source": {
            "file": source_path,
            "original_name": state["original_name"],
            "format": state["detected_format"],
            "mime": state["mime"],
            "sha256": state["sha256"],
            "size_bytes": state["size_bytes"],
            "pages": len(pages) if pages else None,
        },
        "content": {
            "file": content_path,
            "format": "markdown",
            "sha256": content_sha256,
            "chars": content_chars,
            "words": content_words,
            "language": state["language"]["code"],
            "language_method": state["language"]["method"],
            "language_score": state["language"]["score"],
            "normalization": state.get("normalization_ops", []),
            # Inicio de cada página en el Markdown canónico: permite que reindex reproduzca
            # la procedencia sin volver a convertir (ADR-017).
            "page_starts": pages,
        },
        "ingestion": {
            "tool": conversion.get("tool", "docling-serve"),
            "server_version": conversion.get("server_version"),
            "endpoint": conversion["endpoint"],
            "task_id": conversion.get("task_id"),
            "options": conversion["options"],
            "submitted_at": conversion["submitted_at"],
            "converted_at": conversion["converted_at"],
            "processing_time_s": conversion.get("processing_time_s"),
            "docling_status": conversion["status"],
            "docling_errors": conversion.get("errors", []),
            "artifact": artifact_path,
        },
        "validation": {
            "status": state["validation_status"],
            "validated_at": validated_at,
            "structural": {
                **structural.get("stats", {}),
                "warnings": structural.get("warnings", []),
            },
            "fidelity": {
                "method": fidelity.get("method"),
                "reference_tool": fidelity.get("reference_tool"),
                "verifiable": fidelity.get("outcome") != "not_verifiable",
                "outcome": fidelity.get("outcome"),
                "token_coverage": fidelity.get("token_coverage"),
                "numeric_coverage": fidelity.get("numeric_coverage"),
                "low_coverage_units": fidelity.get("low_coverage_units", []),
            },
            "errors": structural.get("errors", []),
            "warnings": state.get("reasons", []),
            "report": state.get("report_path"),
        },
        "access": {"classification": state["classification"]},
        "review": state.get("review"),
        "chunking": None,
        "publication": {
            "status": publication.value,
            "published_at": None,
            "approved_by": (state.get("review") or {}).get("reviewer", "auto"),
            "verification": state["verification"],
        },
    }
