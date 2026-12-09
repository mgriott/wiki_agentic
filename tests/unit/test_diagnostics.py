from __future__ import annotations

import pytest
import respx
from httpx import Response

from wiki_agentica.application.diagnostics import (
    CheckResult,
    CheckStatus,
    overall_status,
    run_checks,
)


def _ok() -> CheckResult:
    return CheckResult("ok", CheckStatus.OK, "bien")


def _boom() -> CheckResult:
    raise RuntimeError("se rompió")


def test_failing_check_is_reported_without_stopping_others() -> None:
    results = run_checks([_boom, _ok])
    assert [r.status for r in results] == [CheckStatus.ERROR, CheckStatus.OK]
    assert results[0].name == "_boom"
    assert "se rompió" in results[0].detail


def test_overall_status_takes_the_worst() -> None:
    warn = CheckResult("w", CheckStatus.WARN, "")
    err = CheckResult("e", CheckStatus.ERROR, "")
    assert overall_status([_ok()]) is CheckStatus.OK
    assert overall_status([_ok(), warn]) is CheckStatus.WARN
    assert overall_status([warn, err]) is CheckStatus.ERROR


def _ollama_server(base: str, size_gb: float) -> None:
    gb = 1024**3
    respx.get(f"{base}/api/tags").mock(
        return_value=Response(200, json={"models": [{"name": "big:1b", "size": int(size_gb * gb)}]})
    )
    respx.post(f"{base}/api/show").mock(return_value=Response(200, json={"parameters": ""}))
    respx.get(f"{base}/api/ps").mock(return_value=Response(200, json={"models": []}))


@respx.mock
def test_memory_check_applies_only_to_a_server_on_this_machine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from wiki_agentica.adapters.outbound.llm import diagnostics

    monkeypatch.setattr(diagnostics, "_available_memory", lambda *_: 2 * 1024**3)
    _ollama_server("http://127.0.0.1:11434", 20)
    _ollama_server("http://100.64.0.10:11434", 20)

    _status, local = diagnostics._probe_ollama("http://127.0.0.1:11434/v1", "big:1b", 8192, 5)
    _status, remote = diagnostics._probe_ollama("http://100.64.0.10:11434/v1", "big:1b", 8192, 5)

    assert "no cabe en memoria" in local
    assert "no cabe en memoria" not in remote
    assert "servidor remoto" in remote


def test_vectors_check_warns_with_the_fix_when_chunks_have_no_vectors() -> None:
    from wiki_agentica.adapters.outbound.embeddings.diagnostics import check_vectors

    assert check_vectors(lambda: 0).status is CheckStatus.OK
    warned = check_vectors(lambda: 12)
    assert warned.status is CheckStatus.WARN
    assert "12" in warned.detail and "wiki reindex" in warned.detail
    assert check_vectors(_boom_count).status is CheckStatus.WARN


def _boom_count() -> int:
    raise RuntimeError("sin base")
