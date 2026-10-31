from __future__ import annotations

import pytest

from wiki_agentica.adapters.outbound.llm.provider import (
    GROQ_URL,
    InitChatModelProvider,
    LlmConfigurationError,
)
from wiki_agentica.application.ports import ChatModelProvider


def test_none_is_retrieval_only() -> None:
    provider = InitChatModelProvider("none", "")
    assert isinstance(provider, ChatModelProvider)
    assert not provider.configured
    assert provider.get_model() is None


def test_groq_requires_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(LlmConfigurationError, match="GROQ_API_KEY"):
        InitChatModelProvider("groq", "llama-x").get_model()


def test_groq_uses_openai_compatible_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    model = InitChatModelProvider("groq", "llama-x").get_model()
    assert model is not None
    assert type(model).__name__ == "ChatOpenAI"
    assert str(model.openai_api_base) == GROQ_URL  # type: ignore[attr-defined]
    assert model.model_name == "llama-x"  # type: ignore[attr-defined]
    assert model.temperature == 0.0  # type: ignore[attr-defined]


def test_unknown_provider() -> None:
    with pytest.raises(LlmConfigurationError):
        InitChatModelProvider("magic", "m").get_model()


def test_ollama_disables_thinking_by_default() -> None:
    model = InitChatModelProvider("ollama", "qwen3:8b").get_model()
    assert model is not None
    assert model.reasoning_effort == "none"  # type: ignore[attr-defined]
    assert "11434" in str(model.openai_api_base)  # type: ignore[attr-defined]


def test_groq_key_and_reasoning_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    provider = InitChatModelProvider(
        "groq", "openai/gpt-oss-120b", api_key="gsk_x", reasoning_effort="low"
    )
    model = provider.get_model()
    assert model is not None
    assert model.reasoning_effort == "low"  # type: ignore[attr-defined]
    assert model.openai_api_key.get_secret_value() == "gsk_x"  # type: ignore[attr-defined]


def test_max_tokens_caps_responses_only_when_set() -> None:
    capped = InitChatModelProvider("ollama", "qwen3:4b", max_tokens=1024)
    assert capped._kwargs()["max_tokens"] == 1024
    assert "max_tokens" not in InitChatModelProvider("ollama", "qwen3:4b")._kwargs()
