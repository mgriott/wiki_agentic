"""Rutas del grafo de ingesta (§11.4, aceptación de E3)."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path

import pytest

from tests.fakes.external import make_conversion
from tests.fakes.stores import InMemorySearchIndex
from tests.fixtures import generators as gen
from tests.graphs.harness import Harness
from wiki_agentica.application.ports import ConversionError, SearchQuery
from wiki_agentica.domain.metadata import schema_errors
from wiki_agentica.domain.pages import PAGE_BREAK_MARKER
from wiki_agentica.domain.states import (
    JobState,
    LocatorKind,
    PublicationPolicyMode,
    PublicationStatus,
    ReviewDecision,
)

FAITHFUL = (
    f"## Sección 1\n\n{gen.INFORME_P1}\n\n{PAGE_BREAK_MARKER}\n\n## Sección 2\n\n{gen.INFORME_P2}\n"
)
LOSSY = f"## Sección 1\n\n{gen.INFORME_P1}\n"  # falta la página 2


@pytest.fixture
def pdf(tmp_path: Path) -> Path:
    return gen.make_pdf(tmp_path / "informe anual.pdf")


@pytest.fixture
def h(tmp_path: Path) -> Harness:
    harness = Harness(tmp_path / "data")
    harness.converter.default = lambda _path: make_conversion(FAITHFUL)
    return harness


async def test_happy_path_publishes_with_traceability(h: Harness, pdf: Path) -> None:
    sha = hashlib.sha256(pdf.read_bytes()).hexdigest()
    outcome = await h.ingest(pdf, expect_sha256=sha)
    assert outcome.state is JobState.PUBLISHED, outcome
    assert h.states(outcome.job_id) == [
        "RECEIVED",
        "EXTRACTED",
        "NORMALIZED",
        "NORMALIZED",
        "VALIDATED",
        "VALIDATED",
        "CHUNKED",
        "INDEXED",
        "PUBLISHED",
    ]
    meta = h.metadata.read("default", "DOC-000001")
    assert meta is not None
    assert schema_errors(meta) == []
    assert meta["source"]["sha256"] == sha
    assert meta["publication"]["status"] == "published"
    assert meta["publication"]["verification"] == "verified"
    assert meta["validation"]["fidelity"]["outcome"] == "passed"
    assert meta["source"]["pages"] == 2
    assert h.corpus.sha256(meta["source"]["file"]) == sha  # original intacto
    assert PAGE_BREAK_MARKER not in h.corpus.read_text(meta["content"]["file"])
    assert h.corpus.exists(meta["validation"]["report"])
    assert "DOC-000001" in (h.root / "workspaces/default/index.md").read_text()
    assert not (h.root / "workspaces/default/staging" / outcome.job_id).exists()
    hits = h.index.search(SearchQuery("default", "logísticos"))
    assert hits and hits[0].locator.kind is LocatorKind.PAGES
    assert hits[0].locator.pages == (2,)
    assert h.documents.get("DOC-000001").publication_status is PublicationStatus.PUBLISHED  # type: ignore[union-attr]


async def test_lossy_conversion_pauses_for_review_then_approve(h: Harness, pdf: Path) -> None:
    h.converter.default = lambda _p: make_conversion(LOSSY)
    outcome = await h.ingest(pdf)
    assert outcome.state is JobState.NEEDS_REVIEW
    assert outcome.interrupted
    assert h.index.search(SearchQuery("default", "facturación")) == []  # invisible hasta publicar
    approved = await h.runner.review(outcome.job_id, ReviewDecision.APPROVE, "ana", "ok")
    assert approved.state is JobState.PUBLISHED
    meta = h.metadata.read("default", "DOC-000001")
    assert meta is not None
    assert meta["review"]["reviewer"] == "ana"
    assert meta["validation"]["status"] == "needs_review"
    assert meta["validation"]["fidelity"]["low_coverage_units"] == ["p2"]
    assert schema_errors(meta) == []


async def test_review_reject_goes_to_quarantine(h: Harness, pdf: Path) -> None:
    h.converter.default = lambda _p: make_conversion(LOSSY)
    outcome = await h.ingest(pdf)
    rejected = await h.runner.review(outcome.job_id, ReviewDecision.REJECT, "ana", "faltan cifras")
    assert rejected.state is JobState.QUARANTINED
    folder = next((h.root / "workspaces/default/quarantine/DOC-000001").iterdir())
    assert (folder / "informe anual.pdf").exists()
    assert "faltan cifras" in (folder / "report.json").read_text()
    assert h.metadata.read("default", "DOC-000001") is None  # nunca llegó al corpus


async def test_review_requires_paused_job(h: Harness, pdf: Path) -> None:
    outcome = await h.ingest(pdf)
    with pytest.raises(Exception, match="pendiente de revisión"):
        await h.runner.review(outcome.job_id, ReviewDecision.APPROVE, "ana")


async def test_empty_markdown_is_quarantined(h: Harness, pdf: Path) -> None:
    h.converter.default = lambda _p: make_conversion("<!-- image -->\n")
    outcome = await h.ingest(pdf)
    assert outcome.state is JobState.QUARANTINED
    assert "markdown_empty" in (outcome.error or "")


async def test_duplicate_and_rejections(h: Harness, pdf: Path, tmp_path: Path) -> None:
    first = await h.ingest(pdf)
    assert first.state is JobState.PUBLISHED
    copy = tmp_path / "otro nombre.pdf"
    copy.write_bytes(pdf.read_bytes())
    duplicate = await h.ingest(copy)  # "no importa el nombre": mismo hash ⇒ duplicado
    assert duplicate.state is JobState.DUPLICATE
    bad_hash = await h.ingest(gen.make_pdf(tmp_path / "x.pdf", ("otro",)), expect_sha256="0" * 64)
    assert bad_hash.state is JobState.REJECTED
    legacy = tmp_path / "viejo.doc"
    legacy.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600)
    rejected = await h.ingest(legacy)
    assert rejected.state is JobState.REJECTED
    assert ".docx" in (rejected.error or "")
    assert h.converter.calls == [
        h.corpus.resolve(f"workspaces/default/staging/{first.job_id}/informe anual.pdf")
    ]


async def test_transient_failures_are_retried(h: Harness, pdf: Path) -> None:
    h.converter.failures = [ConversionError("503", transient=True)] * 2
    outcome = await h.ingest(pdf)
    assert outcome.state is JobState.PUBLISHED
    assert len(h.converter.calls) == 3


async def test_permanent_failure_and_manual_retry(h: Harness, pdf: Path) -> None:
    h.converter.failures = [ConversionError("PDF corrupto", transient=False)]
    failed = await h.ingest(pdf)
    assert failed.state is JobState.FAILED
    assert "PDF corrupto" in (failed.error or "")
    retried = await h.runner.run(failed.job_id)  # reintento manual desde START
    assert retried.state is JobState.PUBLISHED
    assert h.jobs.get(failed.job_id).attempts == 1  # type: ignore[union-attr]


async def test_exhausted_transient_errors_mark_failed(h: Harness, pdf: Path) -> None:
    h.converter.failures = [ConversionError("timeout", transient=True)] * 3
    outcome = await h.ingest(pdf)
    assert outcome.state is JobState.FAILED


class _Crash(BaseException):
    """Simula que el proceso muere (no es una Exception: el runner no la captura)."""


class _CrashingIndex(InMemorySearchIndex):
    def publish(self, document, chunks) -> None:
        raise _Crash


async def test_crash_mid_run_resumes_from_checkpoint(h: Harness, pdf: Path) -> None:
    job_id = h.submit(pdf)
    crashing = h.build_runner(index=_CrashingIndex())
    with pytest.raises(_Crash):
        await crashing.run(job_id)
    assert h.jobs.get(job_id).state is JobState.CHUNKED  # type: ignore[union-attr]
    calls_before = len(h.converter.calls)
    outcome = await h.build_runner().resume(job_id)  # proceso nuevo, mismo checkpointer
    assert outcome.state is JobState.PUBLISHED
    assert len(h.converter.calls) == calls_before  # no reconvierte: sigue desde el checkpoint


async def test_image_publishes_unverified_in_provisional(h: Harness, tmp_path: Path) -> None:
    h.converter.default = lambda _p: make_conversion("## Factura 2024 total 1250\n")
    outcome = await h.ingest(gen.make_png(tmp_path / "factura.png"))
    assert outcome.state is JobState.PUBLISHED
    meta = h.metadata.read("default", "DOC-000001")
    assert meta is not None
    assert meta["publication"]["verification"] == "unverified"
    assert meta["validation"]["status"] == "needs_review"
    assert schema_errors(meta) == []


async def test_image_needs_review_in_strict(tmp_path: Path) -> None:
    h = Harness(tmp_path / "data", mode=PublicationPolicyMode.STRICT)
    h.converter.default = lambda _p: make_conversion("## Factura\n\ntexto\n")
    outcome = await h.ingest(gen.make_png(tmp_path / "factura.png"))
    assert outcome.state is JobState.NEEDS_REVIEW


async def test_new_version_replaces_previous_chunks(h: Harness, pdf: Path, tmp_path: Path) -> None:
    await h.ingest(pdf)
    v2_text = (
        "Informe revisado. La facturación consolidada alcanzó 1300 millones durante 2024 con "
        "un margen operativo del 19 por ciento y una plantilla de 3500 empleados."
    )
    v2 = gen.make_pdf(tmp_path / "informe v2.pdf", (v2_text,))
    h.converter.default = lambda _p: make_conversion(f"## Sección 1\n\n{v2_text}\n")
    outcome = await h.ingest(v2, replaces_doc_id="DOC-000001")
    assert outcome.state is JobState.PUBLISHED
    meta = h.metadata.read("default", "DOC-000001")
    assert meta is not None
    assert (meta["version"]["number"], meta["version"]["supersedes"]) == (2, 1)
    assert h.index.search(SearchQuery("default", "logísticos")) == []  # v1 ya no está
    hits = h.index.search(SearchQuery("default", "revisado"))
    assert {hit.chunk_id.split("#")[0] for hit in hits} == {"DOC-000001@v2"}


async def test_single_page_pdf_gets_page_locator(h: Harness, tmp_path: Path) -> None:
    one = gen.make_pdf(tmp_path / "una.pdf", (gen.INFORME_P1,))
    result = make_conversion(f"## Única\n\n{gen.INFORME_P1}\n")
    h.converter.default = lambda _p: replace(result, docling_json={"texts": [], "pages": {"1": {}}})
    assert (await h.ingest(one)).state is JobState.PUBLISHED
    hits = h.index.search(SearchQuery("default", "facturación"))
    assert hits[0].locator.pages == (1,)


async def test_same_original_pending_review_is_duplicate(
    h: Harness, pdf: Path, tmp_path: Path
) -> None:
    h.converter.default = lambda _p: make_conversion(LOSSY)
    first = await h.ingest(pdf)
    assert first.state is JobState.NEEDS_REVIEW
    copy = tmp_path / "copia.pdf"
    copy.write_bytes(pdf.read_bytes())
    second = await h.ingest(copy)  # el primero sigue en revisión: no se convierte otra vez
    assert second.state is JobState.DUPLICATE
    assert first.job_id in h.jobs.list_events(second.job_id)[-1].message
    assert len(h.converter.calls) == 1
    sha = hashlib.sha256(pdf.read_bytes()).hexdigest()
    assert h.jobs.get(first.job_id).source_sha256 == sha  # type: ignore[union-attr]


async def test_quarantined_original_can_be_uploaded_again(h: Harness, pdf: Path) -> None:
    h.converter.default = lambda _p: make_conversion("<!-- image -->\n")
    first = await h.ingest(pdf)
    assert first.state is JobState.QUARANTINED
    h.converter.default = lambda _p: make_conversion(FAITHFUL)
    again = await h.ingest(pdf)  # cuarentena es terminal: un reenvío explícito se procesa
    assert again.state is JobState.PUBLISHED


async def test_manual_retries_are_limited(h: Harness, pdf: Path) -> None:
    from tests.fakes.stores import InMemoryWorkspaceRepository
    from wiki_agentica.application.services import WikiApp
    from wiki_agentica.domain.errors import DomainError

    h.config = replace(h.config, max_manual_retries=1)
    h.runner = h.build_runner()
    app = WikiApp(
        deps=h.deps(),
        runner=h.runner,
        ids=h.ids,
        workspaces=InMemoryWorkspaceRepository(),
        chat=None,  # type: ignore[arg-type]
    )
    h.converter.failures = [ConversionError("PDF corrupto", transient=False)] * 2
    failed = await h.ingest(pdf)
    assert (await app.retry(failed.job_id)).state is JobState.FAILED
    with pytest.raises(DomainError, match="límite 1"):
        await app.retry(failed.job_id)


async def test_classification_default_requested_and_inherited(
    h: Harness, pdf: Path, tmp_path: Path
) -> None:
    first = await h.ingest(pdf)
    meta = h.metadata.read("default", "DOC-000001")
    assert meta is not None and meta["access"] == {"classification": "internal"}
    assert schema_errors(meta) == []
    (doc,) = h.index.list_documents("default")
    assert doc.classification.value == "internal" and doc.original_name == "informe anual.pdf"

    secret = await h.ingest(
        gen.make_pdf(tmp_path / "plan.pdf", ("plan", "reservado")), classification="confidential"
    )
    assert secret.state is JobState.PUBLISHED
    assert h.metadata.read("default", "DOC-000002")["access"]["classification"] == "confidential"  # type: ignore[index]

    # una versión nueva sin clasificación explícita hereda la de la versión previa
    v2 = await h.ingest(
        gen.make_pdf(tmp_path / "plan v2.pdf", ("plan", "revisado")), replaces_doc_id="DOC-000002"
    )
    assert v2.state is JobState.PUBLISHED and first.state is JobState.PUBLISHED
    meta2 = h.metadata.read("default", "DOC-000002")
    assert meta2 is not None and meta2["version"]["number"] == 2
    assert meta2["access"]["classification"] == "confidential"
