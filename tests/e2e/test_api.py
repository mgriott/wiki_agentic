"""API HTTP de punta a punta (aceptación E5): worker secuencial, revisión que no bloquea,
búsqueda concurrente con la ingesta y SSE de progreso."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.fakes.docling_server import FakeDoclingState, ScriptedConversion, create_fake_docling
from tests.fixtures import generators as gen
from wiki_agentica.adapters.inbound.http.app import create_http_app
from wiki_agentica.adapters.outbound.docling_serve.client import DoclingServeConverter
from wiki_agentica.application.ports import DocumentConverter
from wiki_agentica.bootstrap.container import Container
from wiki_agentica.bootstrap.settings import Settings
from wiki_agentica.domain.models import JobEvent
from wiki_agentica.domain.pages import PAGE_BREAK_MARKER

FAITHFUL = (
    f"## Sección 1\n\n{gen.INFORME_P1}\n\n{PAGE_BREAK_MARKER}\n\n## Sección 2\n\n{gen.INFORME_P2}\n"
)
OTHER_TEXT = "Manual de compras: los proveedores se homologan cada trimestre mediante auditoría."


class _TestContainer(Container):
    docling: FakeDoclingState

    def docling_converter(self) -> DocumentConverter:
        transport = httpx.ASGITransport(app=create_fake_docling(self.docling))
        return DoclingServeConverter(
            "http://docling.test", self.clock, poll_interval_s=0.01, transport=transport
        )


@pytest.fixture
def env(tmp_path: Path) -> Iterator[tuple[TestClient, _TestContainer, list[tuple[str, str]]]]:
    container = _TestContainer(Settings(data_dir=tmp_path / "data", max_upload_mb=1))
    container.docling = FakeDoclingState(default=ScriptedConversion(FAITHFUL))
    order: list[tuple[str, str]] = []

    def record(event: JobEvent) -> None:
        order.append((event.job_id, event.state.value))

    container.events.add_listener(record)
    container.prepare_storage()
    app = create_http_app(lambda: [], container.http_context)
    with TestClient(app) as client:
        yield client, container, order


def _upload(client: TestClient, path: Path, **form: str) -> Any:
    with path.open("rb") as handle:
        return client.post(
            "/api/v1/workspaces/default/documents",
            files={"file": (path.name, handle, "application/octet-stream")},
            data=form,
        )


def _wait(client: TestClient, job_id: str, states: set[str], timeout: float = 10) -> dict:  # type: ignore[type-arg]
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["state"] in states:
            return job  # type: ignore[no-any-return]
        time.sleep(0.02)
    raise AssertionError(f"{job_id} no llegó a {states}: {job['state']}")


DONE = {"PUBLISHED", "NEEDS_REVIEW", "FAILED", "QUARANTINED", "DUPLICATE", "REJECTED"}


def test_upload_progress_publish_and_query(env, tmp_path: Path) -> None:
    client, _container, _order = env
    pdf = gen.make_pdf(tmp_path / "informe.pdf")
    accepted = _upload(client, pdf)
    assert accepted.status_code == 202
    job_id = accepted.json()["job_id"]
    job = _wait(client, job_id, DONE)
    assert job["state"] == "PUBLISHED"
    assert job["doc_id"] == "DOC-000001"
    assert job["validation_report"]["decision"] == "pass"
    assert [e["state"] for e in job["events"]][-1] == "PUBLISHED"

    with client.stream("GET", f"/api/v1/jobs/{job_id}/events") as stream:
        body = "".join(stream.iter_text())
    states = [
        json.loads(line[6:])["state"]
        for line in body.splitlines()
        if line.startswith("data: ") and '"message"' in line
    ]
    assert states[0] == "RECEIVED" and states[-1] == "PUBLISHED"
    assert "event: end" in body

    hits = client.get("/api/v1/workspaces/default/search", params={"q": "logísticos"}).json()
    assert hits[0]["locator"] == {"kind": "pages", "pages": [2], "sheets": [], "slides": []}
    docs = client.get("/api/v1/workspaces/default/documents").json()
    assert docs[0]["publication_status"] == "published"
    assert docs[0]["verification"] == "verified"
    meta = client.get("/api/v1/documents/DOC-000001").json()
    assert meta["source"]["original_name"] == "informe.pdf"
    md = client.get("/api/v1/documents/DOC-000001/markdown")
    assert md.text.startswith("## Sección 1")
    source = client.get("/api/v1/documents/DOC-000001/source")
    assert source.headers["content-type"] == "application/pdf"
    assert source.content == pdf.read_bytes()
    section = client.get("/api/v1/documents/DOC-000001/sections/s0002")
    assert section.status_code == 200 and section.json()["locator"]["pages"] == [2]
    assert client.get("/api/v1/documents/DOC-000404").status_code == 404


def test_sequential_queue_review_does_not_block(env, tmp_path: Path) -> None:
    client, container, order = env
    lossy = gen.make_pdf(tmp_path / "perdida.pdf", ("Texto que Docling perderá por completo " * 9,))
    good = gen.make_pdf(tmp_path / "manual.pdf", (OTHER_TEXT,))
    container.docling.scripts["perdida.pdf"] = ScriptedConversion(
        "## Nada útil\n\nx y z\n", polls_before_done=20
    )
    container.docling.scripts["manual.pdf"] = ScriptedConversion(f"## Manual\n\n{OTHER_TEXT}\n")
    first = _upload(client, lossy).json()["job_id"]
    second = _upload(client, good).json()["job_id"]
    assert _wait(client, first, DONE)["state"] == "NEEDS_REVIEW"
    assert _wait(client, second, DONE)["state"] == "PUBLISHED"  # la revisión no bloquea

    # uno tras otro: el segundo no empieza a convertir hasta que el primero se pausa
    first_paused = order.index((first, "NEEDS_REVIEW"))
    second_extracted = order.index((second, "EXTRACTED"))
    assert second_extracted > first_paused

    reviewed = client.post(
        f"/api/v1/jobs/{first}/review",
        json={"decision": "reject", "reviewer": "ana", "notes": "ilegible"},
    )
    assert reviewed.json()["state"] == "QUARANTINED"
    again = client.post(
        f"/api/v1/jobs/{first}/review", json={"decision": "approve", "reviewer": "x"}
    )
    assert again.status_code == 409


def test_search_answers_while_ingesting(env, tmp_path: Path) -> None:
    client, container, _ = env
    first = _upload(client, gen.make_pdf(tmp_path / "a.pdf")).json()["job_id"]
    _wait(client, first, DONE)
    container.docling.default = ScriptedConversion(
        f"## Manual\n\n{OTHER_TEXT}\n", polls_before_done=60
    )
    slow = _upload(client, gen.make_pdf(tmp_path / "b.pdf", (OTHER_TEXT,))).json()["job_id"]
    _wait(client, slow, {"RECEIVED"}, timeout=1)
    started = time.monotonic()
    hits = client.get("/api/v1/workspaces/default/search", params={"q": "facturación"}).json()
    assert time.monotonic() - started < 1.0
    assert hits and all(h["doc_id"] == "DOC-000001" for h in hits)  # b.pdf aún invisible
    assert client.get(f"/api/v1/jobs/{slow}").json()["state"] not in {"PUBLISHED"}
    assert _wait(client, slow, DONE)["state"] == "PUBLISHED"


def test_upload_errors(env, tmp_path: Path) -> None:
    client, _, _ = env
    legacy = tmp_path / "viejo.doc"
    legacy.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600)
    resp = _upload(client, legacy)
    assert resp.status_code == 415
    assert ".docx" in resp.json()["detail"]
    big = tmp_path / "grande.pdf"
    big.write_bytes(b"%PDF-1.7\n" + b"0" * (2 * 1024 * 1024))
    assert _upload(client, big).status_code == 413
    assert (
        client.post(
            "/api/v1/workspaces/nope/documents",
            files={"file": ("a.pdf", b"%PDF", "application/pdf")},
        ).status_code
        == 404
    )
    assert client.get("/api/v1/jobs/JOB-X").status_code == 404
    assert client.post("/api/v1/jobs/JOB-X/retry").status_code == 404


def test_health_reports_worker(env) -> None:
    client, _, _ = env
    body = client.get("/health").json()
    assert body["workers"]["default"]["running"] is True


def test_worker_reconciles_vault_edits_on_its_own(tmp_path: Path) -> None:
    """Una edición hecha en Obsidian (o con el servidor apagado) se publica sola (F2-E4)."""
    settings = Settings(data_dir=tmp_path / "data", vault_sync_interval_s=0.05)
    container = _TestContainer(settings)
    container.docling = FakeDoclingState(default=ScriptedConversion(FAITHFUL))
    container.prepare_storage()
    app = create_http_app(lambda: [], container.http_context)
    pdf = gen.make_pdf(tmp_path / "informe.pdf")
    with TestClient(app) as client:
        job = _upload(client, pdf).json()
        assert _wait(client, job["job_id"], DONE)["state"] == "PUBLISHED"
        page = tmp_path / "data/workspaces/default/knowledge/DOC-000001.md"
        page.write_text(
            page.read_text().replace("Informe de gestión anual.", "Informe anual, resumen.", 1)
        )
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            jobs = client.get("/api/v1/workspaces/default/jobs").json()
            edits = [j for j in jobs if j["job_id"] != job["job_id"]]
            if edits and edits[0]["state"] in DONE:
                break
            time.sleep(0.05)
        assert edits and edits[0]["state"] == "PUBLISHED", edits
        hits = client.get("/api/v1/workspaces/default/search", params={"q": "resumen"}).json()
        assert hits and hits[0]["chunk_id"].startswith("DOC-000001@v2#")


def test_request_id_is_echoed_and_correlated(env, tmp_path: Path) -> None:
    client, _container, _ = env
    response = client.get(
        "/api/v1/workspaces/default/documents", headers={"X-Request-ID": "req-abc-123"}
    )
    assert response.headers["X-Request-ID"] == "req-abc-123"
    generated = client.get("/api/v1/workspaces/default/documents").headers["X-Request-ID"]
    assert len(generated) == 32
    body = {"message": "facturación", "thread_id": None}
    with client.stream(
        "POST", "/api/v1/workspaces/default/chat", json=body, headers={"X-Request-ID": "req-chat-1"}
    ) as resp:
        _ = resp.read()
    store = client.app.state.ctx.wiki.traces
    store.flush()
    http = store.events_for("req-abc-123")
    assert http and http[0]["event"] == "http.request" and http[0]["route"].endswith("/documents")
    chat_events = store.events_for("req-chat-1")
    run_ids = {e.get("run_id") for e in chat_events if e["event"] != "http.request"}
    assert len(run_ids) == 1 and None not in run_ids  # el chat queda atado a la petición
    runs = client.get("/api/v1/runs").json()
    assert runs and runs[0]["run_id"] in run_ids
    assert client.get(f"/api/v1/runs/{runs[0]['run_id']}").json()["events"]
