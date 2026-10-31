"""CLI ``wiki doctor`` y ``/health`` cableados con resultados controlados."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

import typer
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from wiki_agentica.adapters.inbound.cli.app import build_cli as _build_cli
from wiki_agentica.adapters.inbound.http.app import create_http_app
from wiki_agentica.application.diagnostics import CheckResult, CheckStatus
from wiki_agentica.application.services import WikiApp


def build_cli(doctor: Callable[[], list[CheckResult]]) -> typer.Typer:
    return _build_cli(
        doctor,
        app_factory=_no_app,
        add_listener=lambda _listener: None,
        default_workspace="default",
    )


def _no_app() -> AbstractAsyncContextManager[WikiApp]:
    raise AssertionError("doctor no debe construir la aplicación")


OK = CheckResult("sqlite_fts5", CheckStatus.OK, "bien")
WARN = CheckResult("llm", CheckStatus.WARN, "sin LLM")
ERR = CheckResult("docling_serve", CheckStatus.ERROR, "no responde")


def test_doctor_exit_code_reflects_errors() -> None:
    runner = CliRunner()
    ok = runner.invoke(build_cli(lambda: [OK, WARN]), ["doctor"])
    assert ok.exit_code == 0, ok.output
    assert "Estado general: warn" in ok.output
    bad = runner.invoke(build_cli(lambda: [OK, ERR]), ["doctor"])
    assert bad.exit_code == 1
    assert "docling_serve" in bad.output


def test_health_endpoint() -> None:
    client = TestClient(create_http_app(lambda: [OK, WARN]))
    body = client.get("/health").json()
    assert body["status"] == "warn"
    assert {c["name"] for c in body["checks"]} == {"sqlite_fts5", "llm"}


def test_real_container_builds_and_runs_checks(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("WIKI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("WIKI_DOCLING_URL", "http://127.0.0.1:9")  # puerto cerrado
    from wiki_agentica.bootstrap.container import build_container

    container = build_container()
    container.prepare_storage()
    results = {r.name: r.status for r in container.run_health()}
    assert results["data_dir"] is CheckStatus.OK
    assert results["sqlite_fts5"] is CheckStatus.OK
    assert results["docling_serve"] is CheckStatus.ERROR
    assert (tmp_path / "workspaces" / "default" / "staging").is_dir()


def test_frontend_is_served_when_built(tmp_path) -> None:
    (tmp_path / "index.html").write_text("<div id=root></div>")
    client = TestClient(create_http_app(lambda: [OK], frontend_dist=tmp_path))
    index = client.get("/")
    assert "id=root" in index.text
    assert index.headers["cache-control"] == "no-cache"
    assert client.get("/health").json()["status"] == "ok"  # la API tiene prioridad
