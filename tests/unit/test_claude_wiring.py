"""Cableado de Claude en el contenedor (ADR-037): fichas, clasificación y secretos."""

from __future__ import annotations

from pathlib import Path

import pytest

from wiki_agentica.bootstrap.container import Container
from wiki_agentica.bootstrap.settings import Settings
from wiki_agentica.domain.states import WITHHELD_FROM_CLOUD

KEY = "sk-ant-test-0123456789"


def _container(tmp_path: Path, **overrides: object) -> Container:
    return Container(Settings(data_dir=tmp_path / "data", **overrides))  # type: ignore[arg-type]


def test_chat_model_is_claude_with_default_model(tmp_path: Path) -> None:
    c = _container(
        tmp_path, llm_provider="anthropic", anthropic_api_key=KEY, llm_model="gemma4:26b"
    )
    model = c.chat_model()
    assert model is not None and type(model).__name__ == "ChatAnthropic"
    assert model.model == "claude-sonnet-5-5"  # type: ignore[attr-defined]
    assert c.chat_run_info()["model"] == "claude-sonnet-5-5"


def test_without_key_the_chat_falls_back_to_retrieval_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert _container(tmp_path, llm_provider="anthropic").chat_model() is None


def test_claude_withholds_confidential_documents_and_skips_local_summaries(tmp_path: Path) -> None:
    c = _container(
        tmp_path, llm_provider="anthropic", anthropic_api_key=KEY, summary_model="gemma4:26b"
    )
    assert c.withheld() == WITHHELD_FROM_CLOUD
    assert c.summary_model() is None  # nunca se envía un modelo local a Anthropic


def test_ollama_keeps_summaries_and_sees_everything(tmp_path: Path) -> None:
    c = _container(tmp_path, llm_provider="ollama", llm_model="m", summary_model="m2")
    assert c.withheld() == frozenset()
    assert c.summary_model() is not None
