"""Entidades y objetos de valor del dominio (§10.1).

Se usan ``dataclasses`` inmutables (ADR-014): el dominio no depende de pydantic.
Las fechas son ``datetime`` con zona horaria; las rutas son ``str`` relativas a la
raíz de datos (§14), para que el dominio no dependa del sistema de archivos.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from wiki_agentica.domain.errors import DomainError
from wiki_agentica.domain.identifiers import format_chunk_id
from wiki_agentica.domain.states import (
    FidelityOutcome,
    JobState,
    LocatorKind,
    PublicationStatus,
    ReviewDecision,
    SourceFormat,
    ValidationDecision,
    ValidationStatus,
    Verification,
    ensure_publication_transition,
    ensure_transition,
)

DEFAULT_WORKSPACE = "default"


def _require_aware(value: datetime, name: str) -> None:
    if value.tzinfo is None:
        raise DomainError(f"{name} debe tener zona horaria")


# ------------------------------------------------------------------ workspace y documentos


@dataclass(frozen=True, slots=True)
class Workspace:
    id: str
    slug: str
    name: str
    created_at: datetime

    def __post_init__(self) -> None:
        _require_aware(self.created_at, "Workspace.created_at")


@dataclass(frozen=True, slots=True)
class Document:
    doc_id: str
    workspace_id: str
    title: str
    current_version: int
    publication_status: PublicationStatus = PublicationStatus.PENDING_REVIEW

    def with_publication(self, target: PublicationStatus) -> Document:
        ensure_publication_transition(self.publication_status, target)
        return replace(self, publication_status=target)


@dataclass(frozen=True, slots=True)
class DocumentPaths:
    """Rutas relativas a la raíz de datos (§15.1)."""

    source: str
    markdown: str | None = None
    artifact: str | None = None
    metadata: str | None = None


@dataclass(frozen=True, slots=True)
class DocumentVersion:
    doc_id: str
    version: int
    source_sha256: str
    original_name: str
    format: SourceFormat
    size_bytes: int
    paths: DocumentPaths
    validation_status: ValidationStatus = ValidationStatus.PENDING
    published_at: datetime | None = None
    supersedes: int | None = None

    def __post_init__(self) -> None:
        if self.version < 1:
            raise DomainError("DocumentVersion.version debe ser >= 1")
        if len(self.source_sha256) != 64:
            raise DomainError("DocumentVersion.source_sha256 debe ser un SHA-256 hexadecimal")
        if self.size_bytes < 0:
            raise DomainError("DocumentVersion.size_bytes no puede ser negativo")

    @property
    def sha12(self) -> str:
        return self.source_sha256[:12]


# ------------------------------------------------------------------ trabajos de ingesta


@dataclass(frozen=True, slots=True)
class IngestionJob:
    """Trabajo de ingesta. ``thread_id`` de LangGraph = ``job_id``."""

    job_id: str
    workspace_id: str
    state: JobState
    created_at: datetime
    updated_at: datetime
    original_name: str
    staging_path: str
    doc_id: str | None = None
    attempts: int = 0
    error: str | None = None
    replaces_doc_id: str | None = None
    expect_sha256: str | None = None
    # "upload": original subido; "edit": cuerpo editado a mano en la bóveda (F2-E4). En una
    # edición, ``replaces_doc_id`` es el documento y ``expect_sha256`` el hash del cuerpo editado.
    kind: str = "upload"
    # SHA-256 del original, fijado en ``register``: detecta reenvíos mientras el primero sigue en
    # curso o en revisión, y permite omitir archivos ya conocidos en una ingesta por lotes.
    source_sha256: str | None = None
    # Clasificación pedida al subir (ADR-027); ``None``: la del documento previo o la por defecto
    classification: str | None = None

    def __post_init__(self) -> None:
        _require_aware(self.created_at, "IngestionJob.created_at")
        _require_aware(self.updated_at, "IngestionJob.updated_at")

    @property
    def thread_id(self) -> str:
        return self.job_id

    def transition_to(
        self, target: JobState, at: datetime, *, error: str | None = None
    ) -> IngestionJob:
        """Devuelve una copia en ``target``; lanza error si la transición no es válida."""
        ensure_transition(self.state, target)
        _require_aware(at, "transition_to.at")
        attempts = self.attempts + 1 if target is JobState.RECEIVED else self.attempts
        return replace(self, state=target, updated_at=at, error=error, attempts=attempts)

    def assign_document(self, doc_id: str) -> IngestionJob:
        return replace(self, doc_id=doc_id)

    def with_source_sha256(self, sha256: str) -> IngestionJob:
        return replace(self, source_sha256=sha256)


@dataclass(frozen=True, slots=True)
class JobEvent:
    job_id: str
    ts: datetime
    state: JobState
    message: str
    data: dict[str, Any] = field(default_factory=dict)


# ------------------------------------------------------------------ fragmentos y citas


@dataclass(frozen=True, slots=True)
class Locator:
    """Dónde está un fragmento en el original: páginas, hojas, diapositivas o solo sección."""

    kind: LocatorKind
    pages: tuple[int, ...] = ()
    sheets: tuple[str, ...] = ()
    slides: tuple[int, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        match self.kind:
            case LocatorKind.PAGES:
                return {"pages": list(self.pages)}
            case LocatorKind.SHEETS:
                return {"sheets": list(self.sheets)}
            case LocatorKind.SLIDES:
                return {"slides": list(self.slides)}
            case LocatorKind.SECTION:
                return {}


@dataclass(frozen=True, slots=True)
class Chunk:
    doc_id: str
    version: int
    ordinal: int
    section_id: str
    heading_path: tuple[str, ...]
    content: str
    char_start: int
    char_end: int
    locator: Locator
    source_sha256: str
    strategy: str = "markdown-headings-v1"

    def __post_init__(self) -> None:
        if not 0 <= self.char_start <= self.char_end:
            raise DomainError("Chunk: char_start/char_end inconsistentes")

    @property
    def chunk_id(self) -> str:
        return format_chunk_id(self.doc_id, self.version, self.ordinal)


@dataclass(frozen=True, slots=True)
class Citation:
    chunk_id: str
    doc_id: str
    title: str
    section: str
    locator: Locator
    verified: bool
    document_verification: Verification = Verification.VERIFIED


@dataclass(frozen=True, slots=True)
class SearchHit:
    chunk_id: str
    doc_id: str
    title: str
    heading_path: tuple[str, ...]
    snippet: str
    score: float
    locator: Locator
    verification: Verification
    section_id: str = ""  # para que el agente pueda leer la sección (get_section)
    original_name: str = ""  # archivo original: trazabilidad del fragmento (guía §7)


@dataclass(frozen=True, slots=True)
class Section:
    doc_id: str
    version: int
    section_id: str
    heading_path: tuple[str, ...]
    content: str
    chunk_ids: tuple[str, ...]
    locator: Locator


@dataclass(frozen=True, slots=True)
class Relation:
    src_doc: str
    dst_doc: str
    kind: str  # explicit_link | lexical_similarity | backlink
    evidence: str


# ------------------------------------------------------------------ validación y revisión


@dataclass(frozen=True, slots=True)
class ReferenceUnit:
    """Una página, hoja o diapositiva con su texto de referencia independiente (§12)."""

    label: str  # "p3", "Ventas", "slide2"…
    kind: LocatorKind
    text: str


@dataclass(frozen=True, slots=True)
class ReferenceText:
    tool: str  # "pdftotext", "ooxml-xml", "html-strip", "plain"
    units: tuple[ReferenceUnit, ...]
    note: str = ""

    @property
    def full_text(self) -> str:
        return "\n".join(unit.text for unit in self.units)


@dataclass(frozen=True, slots=True)
class StructuralReport:
    stats: dict[str, int]
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    @property
    def passed(self) -> bool:
        return not self.errors


@dataclass(frozen=True, slots=True)
class FidelityReport:
    method: str
    outcome: FidelityOutcome
    reference_tool: str | None
    token_coverage: float | None = None
    numeric_coverage: float | None = None
    low_coverage_units: tuple[str, ...] = ()
    missing_terms_sample: tuple[str, ...] = ()
    missing_numbers_sample: tuple[str, ...] = ()
    length_ratio: float | None = None

    @property
    def verifiable(self) -> bool:
        return self.outcome is not FidelityOutcome.NOT_VERIFIABLE


@dataclass(frozen=True, slots=True)
class ValidationReport:
    structural: StructuralReport
    fidelity: FidelityReport
    decision: ValidationDecision
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ReviewRecord:
    reviewer: str
    decision: ReviewDecision
    at: datetime
    notes: str = ""

    def __post_init__(self) -> None:
        _require_aware(self.at, "ReviewRecord.at")
