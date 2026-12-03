"""Estados del dominio y tabla de transiciones válidas (§10.2).

Se amplía el diagrama del brief con transiciones implícitas en el texto (ver ADR-014):

* ``VALIDATED -> QUARANTINED``: ``commit_corpus`` revalida el YAML y puede fallar (§11.3).
* ``CHUNKED | INDEXED -> FAILED``: un error de indexación es reintentable (§11.3, nodo ``index``).
* ``EXTRACTED | NORMALIZED | VALIDATED -> FAILED``: errores inesperados (E/S, bugs) en nodos.
* ``FAILED -> RECEIVED``: reintento manual (``POST /jobs/{id}/retry``).
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum

from wiki_agentica.domain.errors import InvalidStateTransitionError


class JobState(StrEnum):
    RECEIVED = "RECEIVED"
    EXTRACTED = "EXTRACTED"
    NORMALIZED = "NORMALIZED"
    VALIDATED = "VALIDATED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    CHUNKED = "CHUNKED"
    INDEXED = "INDEXED"
    PUBLISHED = "PUBLISHED"
    DUPLICATE = "DUPLICATE"
    REJECTED = "REJECTED"
    FAILED = "FAILED"
    QUARANTINED = "QUARANTINED"

    @property
    def is_terminal(self) -> bool:
        return self in TERMINAL_JOB_STATES

    @property
    def is_paused(self) -> bool:
        """``NEEDS_REVIEW`` es una pausa (``interrupt``), no un terminal."""
        return self is JobState.NEEDS_REVIEW


TERMINAL_JOB_STATES: frozenset[JobState] = frozenset(
    {
        JobState.PUBLISHED,
        JobState.DUPLICATE,
        JobState.REJECTED,
        JobState.FAILED,
        JobState.QUARANTINED,
    }
)

_J = JobState
JOB_TRANSITIONS: Mapping[JobState, frozenset[JobState]] = {
    _J.RECEIVED: frozenset({_J.DUPLICATE, _J.REJECTED, _J.EXTRACTED, _J.FAILED}),
    _J.EXTRACTED: frozenset({_J.NORMALIZED, _J.FAILED}),
    _J.NORMALIZED: frozenset({_J.VALIDATED, _J.NEEDS_REVIEW, _J.QUARANTINED, _J.FAILED}),
    _J.NEEDS_REVIEW: frozenset({_J.VALIDATED, _J.QUARANTINED}),
    _J.VALIDATED: frozenset({_J.CHUNKED, _J.QUARANTINED, _J.FAILED}),
    _J.CHUNKED: frozenset({_J.INDEXED, _J.FAILED}),
    _J.INDEXED: frozenset({_J.PUBLISHED, _J.FAILED}),
    _J.FAILED: frozenset({_J.RECEIVED}),
    _J.PUBLISHED: frozenset(),
    _J.DUPLICATE: frozenset(),
    _J.REJECTED: frozenset(),
    _J.QUARANTINED: frozenset(),
}


def can_transition(source: JobState, target: JobState) -> bool:
    return target in JOB_TRANSITIONS[source]


def ensure_transition(source: JobState, target: JobState) -> None:
    """Lanza :class:`InvalidStateTransitionError` si la transición no es válida."""
    if not can_transition(source, target):
        raise InvalidStateTransitionError("IngestionJob", source.value, target.value)


class ValidationStatus(StrEnum):
    PENDING = "pending"
    PASSED = "passed"
    NEEDS_REVIEW = "needs_review"
    FAILED = "failed"


class PublicationStatus(StrEnum):
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    PUBLISHED = "published"
    QUARANTINED = "quarantined"


PUBLICATION_TRANSITIONS: Mapping[PublicationStatus, frozenset[PublicationStatus]] = {
    PublicationStatus.PENDING_REVIEW: frozenset(
        {PublicationStatus.APPROVED, PublicationStatus.PUBLISHED, PublicationStatus.QUARANTINED}
    ),
    PublicationStatus.APPROVED: frozenset(
        {PublicationStatus.PUBLISHED, PublicationStatus.QUARANTINED}
    ),
    PublicationStatus.PUBLISHED: frozenset(),
    PublicationStatus.QUARANTINED: frozenset(),
}


def ensure_publication_transition(source: PublicationStatus, target: PublicationStatus) -> None:
    if target not in PUBLICATION_TRANSITIONS[source]:
        raise InvalidStateTransitionError("Publication", source.value, target.value)


class Verification(StrEnum):
    """Si la fidelidad del documento pudo verificarse contra una referencia (§11.5)."""

    VERIFIED = "verified"
    UNVERIFIED = "unverified"


class FidelityOutcome(StrEnum):
    PASSED = "passed"
    NEEDS_REVIEW = "needs_review"
    NOT_VERIFIABLE = "not_verifiable"


class ValidationDecision(StrEnum):
    """Resultado del nodo ``validate``. ``fail`` y ``quarantine`` llevan a cuarentena (ADR-014)."""

    PASS = "pass"
    REVIEW = "review"
    QUARANTINE = "quarantine"


class ReviewDecision(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"


class PublicationPolicyMode(StrEnum):
    STRICT = "strict"
    PROVISIONAL = "provisional"


class SourceFormat(StrEnum):
    """Formatos reconocibles por firma. Cuáles se admiten es configuración (§12)."""

    PDF = "pdf"
    DOCX = "docx"
    XLSX = "xlsx"
    PPTX = "pptx"
    HTML = "html"
    MARKDOWN = "md"
    CSV = "csv"
    TXT = "txt"
    PNG = "png"
    JPEG = "jpeg"
    TIFF = "tiff"
    BMP = "bmp"
    WEBP = "webp"
    LEGACY_OLE = "ole"  # .doc/.xls/.ppt: se rechaza en el MVP (Q4)

    @property
    def is_image(self) -> bool:
        return self in {
            SourceFormat.PNG,
            SourceFormat.JPEG,
            SourceFormat.TIFF,
            SourceFormat.BMP,
            SourceFormat.WEBP,
        }


class Classification(StrEnum):
    """Clasificación de acceso del documento (guía §10, ADR-027). Se registra y se filtra; cómo
    se aplica en el chat lo fija ADR-033 (sin LLM en la nube para confidential/restricted)."""

    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


# Clasificaciones que no deben llegar a un LLM en la nube (ADR-033).
WITHHELD_FROM_CLOUD = frozenset({Classification.CONFIDENTIAL, Classification.RESTRICTED})


DEFAULT_CLASSIFICATION = Classification.INTERNAL


class LocatorKind(StrEnum):
    PAGES = "pages"
    SHEETS = "sheets"
    SLIDES = "slides"
    SECTION = "section"
