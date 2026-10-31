"""Esquema canónico de metadatos v1 (§14): validación pura (sin I/O).

La comprobación de archivos y hashes reales se hace en la aplicación (``validate_corpus``).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from wiki_agentica.domain.states import (
    Classification,
    PublicationStatus,
    SourceFormat,
    ValidationStatus,
    Verification,
)

SCHEMA_VERSION = 1
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_DOC_RE = re.compile(r"^DOC-\d{6,}$")
_CLASSIFICATIONS = frozenset(c.value for c in Classification)
_SOURCE_FORMATS = frozenset(f.value for f in SourceFormat if f is not SourceFormat.LEGACY_OLE)

_REQUIRED: dict[str, tuple[str, ...]] = {
    "version": ("number", "sha256"),
    "source": ("file", "original_name", "format", "mime", "sha256", "size_bytes"),
    "content": ("file", "format", "sha256", "chars", "words", "language", "language_method"),
    "ingestion": ("tool", "endpoint", "options", "submitted_at", "converted_at", "docling_status"),
    "validation": ("status", "structural", "fidelity", "errors", "warnings"),
    "publication": ("status", "verification"),
}


def schema_errors(meta: Mapping[str, Any]) -> list[str]:
    """Lista de errores de esquema; vacía si el documento de metadatos es válido."""
    errors: list[str] = []
    if meta.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version debe ser {SCHEMA_VERSION}")
    doc_id = meta.get("id")
    if not isinstance(doc_id, str) or not _DOC_RE.match(doc_id):
        errors.append(f"id inválido: {doc_id!r}")
    for key in ("workspace", "title"):
        if not isinstance(meta.get(key), str) or not str(meta.get(key)).strip():
            errors.append(f"{key} obligatorio")

    for group, fields in _REQUIRED.items():
        value = meta.get(group)
        if not isinstance(value, Mapping):
            errors.append(f"{group}: grupo obligatorio")
            continue
        for name in fields:
            if value.get(name) in (None, ""):
                errors.append(f"{group}.{name} obligatorio")
    if errors:
        return errors

    version, source, content = meta["version"], meta["source"], meta["content"]
    validation, publication = meta["validation"], meta["publication"]
    if source["format"] not in _SOURCE_FORMATS:
        errors.append(f"source.format no permitido: {source['format']!r}")
    if content["format"] != "markdown":
        errors.append(f"content.format debe ser markdown: {content['format']!r}")
    access = meta.get("access")  # opcional: los YAML anteriores a ADR-027 no lo tienen
    if access is not None and (
        not isinstance(access, Mapping) or access.get("classification") not in _CLASSIFICATIONS
    ):
        errors.append(
            "access.classification debe ser uno de: " + ", ".join(sorted(_CLASSIFICATIONS))
        )
    for path, sha in (
        ("version.sha256", version["sha256"]),
        ("source.sha256", source["sha256"]),
        ("content.sha256", content["sha256"]),
    ):
        if not isinstance(sha, str) or not _SHA_RE.match(sha):
            errors.append(f"{path}: no es un SHA-256")
    if version["sha256"] != source["sha256"]:
        errors.append("version.sha256 distinto de source.sha256")
    if not isinstance(version["number"], int) or version["number"] < 1:
        errors.append("version.number debe ser un entero >= 1")

    try:
        v_status = ValidationStatus(validation["status"])
    except ValueError:
        errors.append(f"validation.status no permitido: {validation['status']!r}")
        return errors
    try:
        p_status = PublicationStatus(publication["status"])
    except ValueError:
        errors.append(f"publication.status no permitido: {publication['status']!r}")
        return errors
    try:
        verification = Verification(publication["verification"])
    except ValueError:
        errors.append(f"publication.verification no permitido: {publication['verification']!r}")
        return errors

    review = meta.get("review")
    if review is not None and (
        not isinstance(review, Mapping)
        or not all(review.get(k) for k in ("reviewer", "decision", "at"))
    ):
        errors.append("review: debe tener reviewer, decision y at")

    if p_status is PublicationStatus.PUBLISHED:
        approved_by_human = isinstance(review, Mapping) and review.get("decision") == "approve"
        provisional = (
            v_status is ValidationStatus.NEEDS_REVIEW and verification is Verification.UNVERIFIED
        )
        if not (v_status is ValidationStatus.PASSED or approved_by_human or provisional):
            errors.append("publicado sin validación aprobada ni revisión humana")
        if not publication.get("published_at"):
            errors.append("publication.published_at obligatorio si está publicado")
        chunking = meta.get("chunking")
        if not isinstance(chunking, Mapping) or not chunking.get("strategy"):
            errors.append("chunking obligatorio si está publicado")
    if v_status is ValidationStatus.FAILED and p_status is not PublicationStatus.QUARANTINED:
        errors.append("validación fallida solo admite publication.status=quarantined")
    return errors


def classification_of(meta: Mapping[str, Any] | None) -> str | None:
    """Clasificación registrada en el YAML, o ``None`` si no la tiene (anterior a ADR-027)."""
    access = meta.get("access") if meta else None
    value = access.get("classification") if isinstance(access, Mapping) else None
    return value if value in _CLASSIFICATIONS else None


def layout_errors(meta: Mapping[str, Any], file_name: str) -> list[str]:
    """Coherencia entre el YAML y la estructura del corpus (§15.1). Supone ``schema_errors`` vacío.

    ``workspaces/<ws>/metadata/<id>.yaml`` describe ``sources/<id>/<sha12>__<nombre>``,
    ``knowledge/<id>.md`` y, si existe, ``artifacts/<id>/<sha12>.docling.json``, todos bajo la
    misma carpeta de workspace.
    """
    doc_id, sha12 = meta["id"], meta["source"]["sha256"][:12]
    errors: list[str] = []
    if file_name != f"{doc_id}.yaml":
        errors.append(f"el archivo {file_name} no corresponde al id {doc_id}")
    expected = {
        "source.file": (meta["source"]["file"], f"sources/{doc_id}/{sha12}__"),
        "content.file": (meta["content"]["file"], f"knowledge/{doc_id}.md"),
    }
    artifact = meta["ingestion"].get("artifact")
    if artifact:
        expected["ingestion.artifact"] = (artifact, f"artifacts/{doc_id}/{sha12}.docling.json")
    roots: set[str] = set()
    for name, (path, tail) in expected.items():
        parts = str(path).split("/", 2)
        if len(parts) < 3 or parts[0] != "workspaces" or not parts[2].startswith(tail):
            errors.append(f"{name} fuera de su ubicación esperada ({tail}…): {path}")
            continue
        if name != "source.file" and parts[2] != tail:
            errors.append(f"{name} fuera de su ubicación esperada ({tail}): {path}")
        roots.add(parts[1])
    if len(roots) > 1:
        errors.append(f"archivos repartidos en varios workspaces: {sorted(roots)}")
    return errors
