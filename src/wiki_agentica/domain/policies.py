"""Políticas del dominio: formatos admitidos y decisión de publicación (§11.5, §12)."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

from wiki_agentica.domain.models import FidelityReport, StructuralReport
from wiki_agentica.domain.states import (
    FidelityOutcome,
    PublicationPolicyMode,
    SourceFormat,
    ValidationDecision,
    ValidationStatus,
    Verification,
)

# ------------------------------------------------------------------ formatos


@dataclass(frozen=True, slots=True)
class FormatPolicy:
    supported: frozenset[SourceFormat]
    max_size_bytes: int

    @classmethod
    def of(cls, supported: Collection[SourceFormat], max_size_bytes: int) -> FormatPolicy:
        return cls(frozenset(supported), max_size_bytes)

    def rejection_reason(self, detected: SourceFormat | None, size_bytes: int) -> str | None:
        """``None`` si se admite; si no, un mensaje claro para el usuario (→ ``REJECTED``/415)."""
        if size_bytes == 0:
            return "El archivo está vacío."
        if size_bytes > self.max_size_bytes:
            limit_mb = self.max_size_bytes / (1024 * 1024)
            return f"El archivo supera el tamaño máximo permitido ({limit_mb:.0f} MB)."
        if detected is None:
            return "No se reconoce el tipo de archivo por su contenido."
        if detected is SourceFormat.LEGACY_OLE:
            return (
                "Formato Office antiguo (.doc/.xls/.ppt) no admitido: "
                "guárdelo como .docx/.xlsx/.pptx y vuelva a subirlo."
            )
        if detected not in self.supported:
            return f"Formato '{detected.value}' no admitido en esta instalación."
        return None


# ------------------------------------------------------------------ publicación


@dataclass(frozen=True, slots=True)
class PublicationOutcome:
    decision: ValidationDecision
    validation_status: ValidationStatus
    verification: Verification
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PublicationPolicy:
    """Tabla de §11.5. Los errores obligatorios siempre mandan a cuarentena."""

    mode: PublicationPolicyMode = PublicationPolicyMode.PROVISIONAL

    def decide(
        self,
        structural: StructuralReport,
        fidelity: FidelityReport,
        *,
        docling_status: str = "success",
        docling_errors: Collection[str] = (),
        mandatory_errors: Collection[str] = (),
    ) -> PublicationOutcome:
        errors = (*structural.errors, *mandatory_errors)
        if errors:
            return PublicationOutcome(
                ValidationDecision.QUARANTINE,
                ValidationStatus.FAILED,
                Verification.UNVERIFIED,
                tuple(errors),
            )

        verification = Verification.VERIFIED if fidelity.verifiable else Verification.UNVERIFIED
        reasons: list[str] = []
        if docling_status == "partial_success" or docling_errors:
            reasons.append(
                f"docling: conversión '{docling_status}' con {len(docling_errors)} errores"
            )
        if fidelity.outcome is FidelityOutcome.NEEDS_REVIEW:
            reasons.append(
                "fidelidad bajo umbral "
                f"(términos={fidelity.token_coverage}, cifras={fidelity.numeric_coverage}; "
                f"unidades: {', '.join(fidelity.low_coverage_units) or '—'})"
            )
        if reasons:
            return PublicationOutcome(
                ValidationDecision.REVIEW,
                ValidationStatus.NEEDS_REVIEW,
                verification,
                tuple(reasons),
            )

        if fidelity.outcome is FidelityOutcome.NOT_VERIFIABLE:
            reason = "fidelidad no verificable (sin referencia independiente útil)"
            if self.mode is PublicationPolicyMode.STRICT:
                return PublicationOutcome(
                    ValidationDecision.REVIEW,
                    ValidationStatus.NEEDS_REVIEW,
                    Verification.UNVERIFIED,
                    (reason,),
                )
            return PublicationOutcome(
                ValidationDecision.PASS,
                ValidationStatus.NEEDS_REVIEW,
                Verification.UNVERIFIED,
                (f"{reason}; publicado en modo provisional con aviso",),
            )

        return PublicationOutcome(
            ValidationDecision.PASS, ValidationStatus.PASSED, Verification.VERIFIED, ()
        )
