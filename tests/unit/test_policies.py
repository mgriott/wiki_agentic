from __future__ import annotations

import pytest

from wiki_agentica.domain.models import FidelityReport, StructuralReport
from wiki_agentica.domain.policies import FormatPolicy, PublicationPolicy
from wiki_agentica.domain.states import (
    FidelityOutcome,
    PublicationPolicyMode,
    SourceFormat,
    ValidationDecision,
    ValidationStatus,
    Verification,
)

OK_STRUCT = StructuralReport(stats={})
BAD_STRUCT = StructuralReport(stats={}, errors=("markdown_empty: vacío",))
PASSED = FidelityReport("m", FidelityOutcome.PASSED, "pdftotext", 0.98, 1.0)
LOW = FidelityReport("m", FidelityOutcome.NEEDS_REVIEW, "pdftotext", 0.7, 0.8, ("p3",))
UNVERIFIABLE = FidelityReport("m", FidelityOutcome.NOT_VERIFIABLE, None)

STRICT = PublicationPolicy(PublicationPolicyMode.STRICT)
PROVISIONAL = PublicationPolicy(PublicationPolicyMode.PROVISIONAL)


@pytest.mark.parametrize("policy", [STRICT, PROVISIONAL])
def test_mandatory_errors_quarantine(policy: PublicationPolicy) -> None:
    assert policy.decide(BAD_STRUCT, PASSED).decision is ValidationDecision.QUARANTINE
    out = policy.decide(OK_STRUCT, PASSED, mandatory_errors=["hash distinto"])
    assert out.decision is ValidationDecision.QUARANTINE
    assert out.validation_status is ValidationStatus.FAILED
    assert out.reasons == ("hash distinto",)


@pytest.mark.parametrize("policy", [STRICT, PROVISIONAL])
def test_low_fidelity_and_partial_success_require_review(policy: PublicationPolicy) -> None:
    low = policy.decide(OK_STRUCT, LOW)
    assert low.decision is ValidationDecision.REVIEW
    assert "p3" in low.reasons[0]
    partial = policy.decide(OK_STRUCT, PASSED, docling_status="partial_success")
    assert partial.decision is ValidationDecision.REVIEW
    assert partial.verification is Verification.VERIFIED


@pytest.mark.parametrize("policy", [STRICT, PROVISIONAL])
def test_passing_publishes_verified(policy: PublicationPolicy) -> None:
    out = policy.decide(OK_STRUCT, PASSED)
    assert (out.decision, out.validation_status, out.verification) == (
        ValidationDecision.PASS,
        ValidationStatus.PASSED,
        Verification.VERIFIED,
    )


def test_unverifiable_depends_on_mode() -> None:
    strict = STRICT.decide(OK_STRUCT, UNVERIFIABLE)
    assert strict.decision is ValidationDecision.REVIEW
    provisional = PROVISIONAL.decide(OK_STRUCT, UNVERIFIABLE)
    assert provisional.decision is ValidationDecision.PASS
    assert provisional.validation_status is ValidationStatus.NEEDS_REVIEW
    assert provisional.verification is Verification.UNVERIFIED
    assert "provisional" in provisional.reasons[0]


def test_format_policy() -> None:
    policy = FormatPolicy.of({SourceFormat.PDF, SourceFormat.DOCX}, max_size_bytes=1024)
    assert policy.rejection_reason(SourceFormat.PDF, 10) is None
    assert "vacío" in (policy.rejection_reason(SourceFormat.PDF, 0) or "")
    assert "tamaño" in (policy.rejection_reason(SourceFormat.PDF, 2048) or "")
    assert "reconoce" in (policy.rejection_reason(None, 10) or "")
    assert ".docx" in (policy.rejection_reason(SourceFormat.LEGACY_OLE, 10) or "")
    assert "png" in (policy.rejection_reason(SourceFormat.PNG, 10) or "")
