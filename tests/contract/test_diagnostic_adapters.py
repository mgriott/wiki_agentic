from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from wiki_agentica.adapters.outbound.docling_serve.diagnostics import check_docling
from wiki_agentica.adapters.outbound.filesystem.layout import (
    WORKSPACE_DIRS,
    check_data_dir,
    ensure_data_layout,
)
from wiki_agentica.adapters.outbound.llm.diagnostics import check_llm
from wiki_agentica.adapters.outbound.sqlite.diagnostics import check_sqlite_fts5
from wiki_agentica.adapters.outbound.system.clock import SystemClock, UlidGenerator, new_ulid
from wiki_agentica.application.diagnostics import CheckStatus
from wiki_agentica.domain.identifiers import is_job_id

DOCLING = "http://docling.test"


def test_layout_is_created_idempotently(tmp_path: Path) -> None:
    for _ in range(2):
        ensure_data_layout(tmp_path, ("default",))
    assert (tmp_path / "db").is_dir()
    for name in WORKSPACE_DIRS:
        assert (tmp_path / "workspaces" / "default" / name).is_dir()
    assert check_data_dir(tmp_path).status is CheckStatus.OK


def test_data_dir_not_writable(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert check_data_dir(blocker / "sub").status is CheckStatus.ERROR


def test_sqlite_has_fts5_with_diacritics_removal() -> None:
    assert check_sqlite_fts5().status is CheckStatus.OK


@respx.mock
def test_docling_ok_reports_version() -> None:
    respx.get(f"{DOCLING}/health").respond(json={"status": "ok"})
    respx.get(f"{DOCLING}/version").respond(json={"docling-serve": "1.37.0", "docling": "2.138.0"})
    result = check_docling(DOCLING, api_key="secreto")
    assert result.status is CheckStatus.OK
    assert "1.37.0" in result.detail
    assert respx.calls[0].request.headers["X-Api-Key"] == "secreto"


@respx.mock
def test_docling_down_is_an_error() -> None:
    respx.get(f"{DOCLING}/health").mock(side_effect=httpx.ConnectError("refused"))
    assert check_docling(DOCLING).status is CheckStatus.ERROR


def test_llm_none_is_a_warning_not_an_error() -> None:
    assert check_llm("none", "").status is CheckStatus.WARN


def test_llm_missing_model_or_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    result = check_llm("anthropic", "")
    assert result.status is CheckStatus.ERROR


def test_ulids_are_valid_job_ids_and_sortable() -> None:
    gen = UlidGenerator()
    assert is_job_id(gen.new_job_id())
    assert new_ulid(1_000) < new_ulid(2_000)
    assert SystemClock().now().tzinfo is not None


OLLAMA = "http://ollama.test"
GB = 1024**3


def _ollama(
    params: str = "", loaded: list[dict[str, object]] | None = None, base: str = OLLAMA
) -> None:
    respx.get(f"{base}/api/tags").respond(json={"models": [{"name": "qwen3:8b", "size": 5 * GB}]})
    respx.post(f"{base}/api/show").respond(json={"parameters": params})
    respx.get(f"{base}/api/ps").respond(json={"models": loaded or []})


@respx.mock
def test_ollama_model_not_pulled_is_an_error() -> None:
    respx.get(f"{OLLAMA}/api/tags").respond(json={"models": []})
    result = check_llm("ollama", "qwen3:8b", base_url=f"{OLLAMA}/v1")
    assert result.status is CheckStatus.ERROR
    assert "ollama pull qwen3:8b" in result.detail


@respx.mock
def test_ollama_down_is_an_error() -> None:
    respx.get(f"{OLLAMA}/api/tags").mock(side_effect=httpx.ConnectError("refused"))
    assert check_llm("ollama", "qwen3:8b", base_url=OLLAMA).status is CheckStatus.ERROR


@respx.mock
def test_ollama_warns_when_model_does_not_fit_in_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    from wiki_agentica.adapters.outbound.llm import diagnostics

    monkeypatch.setattr(diagnostics, "_available_memory", lambda: 4 * GB)
    local = "http://127.0.0.1:11434"  # la memoria solo cuenta si el servidor es este equipo
    _ollama("num_ctx 16384", base=local)
    result = check_llm("ollama", "qwen3:8b", base_url=f"{local}/v1", num_ctx=16384)
    assert result.status is CheckStatus.WARN
    assert "OOM" in result.detail and "ventana 16384" in result.detail


@respx.mock
def test_ollama_warns_when_context_window_is_undeclared_or_smaller(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from wiki_agentica.adapters.outbound.llm import diagnostics

    monkeypatch.setattr(diagnostics, "_available_memory", lambda: 64 * GB)
    _ollama()
    assert (
        "WIKI_LLM_NUM_CTX no declarado" in check_llm("ollama", "qwen3:8b", base_url=OLLAMA).detail
    )
    _ollama(loaded=[{"name": "qwen3:8b", "context_length": 4096}])
    result = check_llm("ollama", "qwen3:8b", base_url=OLLAMA, num_ctx=16384)
    assert result.status is CheckStatus.WARN and "4096 < WIKI_LLM_NUM_CTX=16384" in result.detail
    _ollama(loaded=[{"name": "qwen3:8b", "context_length": 16384}])
    result = check_llm("ollama", "qwen3:8b", base_url=OLLAMA, num_ctx=16384)
    assert result.status is CheckStatus.OK


@respx.mock
def test_groq_probe_checks_key_and_model() -> None:
    url = "http://groq.test/v1"
    route = respx.get(f"{url}/models")
    route.respond(json={"data": [{"id": "openai/gpt-oss-120b"}]})
    assert check_llm("groq", "openai/gpt-oss-120b", "k", base_url=url).status is CheckStatus.OK
    assert route.calls[0].request.headers["Authorization"] == "Bearer k"
    assert check_llm("groq", "otro", "k", base_url=url).status is CheckStatus.ERROR
    route.respond(status_code=401)
    result = check_llm("groq", "openai/gpt-oss-120b", "mala", base_url=url)
    assert result.status is CheckStatus.ERROR and "clave" in result.detail


@respx.mock
def test_ollama_warns_when_thinking_cannot_be_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    from wiki_agentica.adapters.outbound.llm import diagnostics

    monkeypatch.setattr(diagnostics, "_available_memory", lambda: 64 * GB)
    respx.get(f"{OLLAMA}/api/tags").respond(json={"models": [{"name": "qwen3:4b", "size": GB}]})
    respx.post(f"{OLLAMA}/api/show").respond(
        json={"parameters": "num_ctx 8192", "thinking": {"values": [True], "default": True}}
    )
    respx.get(f"{OLLAMA}/api/ps").respond(json={"models": []})
    result = check_llm("ollama", "qwen3:4b", base_url=OLLAMA, num_ctx=8192)
    assert result.status is CheckStatus.WARN and "razona siempre" in result.detail


ANTHROPIC_MODEL = "https://api.anthropic.com/v1/models/claude-sonnet-5-5"


@respx.mock
def test_anthropic_probe_ok_sends_key_header_only(monkeypatch: pytest.MonkeyPatch) -> None:
    route = respx.get(ANTHROPIC_MODEL).respond(json={"id": "claude-sonnet-5-5"})
    result = check_llm("anthropic", "claude-sonnet-5-5", "sk-ant-test-123")
    assert result.status is CheckStatus.OK
    assert route.calls[0].request.headers["x-api-key"] == "sk-ant-test-123"
    assert "sk-ant" not in result.detail


@respx.mock
def test_anthropic_probe_unknown_model_and_bad_key(monkeypatch: pytest.MonkeyPatch) -> None:
    route = respx.get(ANTHROPIC_MODEL).respond(status_code=404)
    missing = check_llm("anthropic", "claude-sonnet-5-5", "sk-ant-test-123")
    assert missing.status is CheckStatus.ERROR and "modelo" in missing.detail
    route.respond(status_code=401)
    rejected = check_llm("anthropic", "claude-sonnet-5-5", "sk-ant-test-123")
    assert rejected.status is CheckStatus.ERROR and "clave" in rejected.detail


@respx.mock
def test_anthropic_probe_ignores_the_ollama_base_url() -> None:
    route = respx.get(ANTHROPIC_MODEL).respond(json={})
    result = check_llm("anthropic", "claude-sonnet-5-5", "k", base_url="http://ollama.test/v1")
    assert result.status is CheckStatus.OK and route.called


@respx.mock
def test_anthropic_unreachable_is_an_error() -> None:
    respx.get(ANTHROPIC_MODEL).mock(side_effect=httpx.ConnectError("refused"))
    assert check_llm("anthropic", "claude-sonnet-5-5", "k").status is CheckStatus.ERROR


def test_anthropic_without_key_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    result = check_llm("anthropic", "claude-sonnet-5-5")
    assert result.status is CheckStatus.ERROR and "ANTHROPIC_API_KEY" in result.detail
