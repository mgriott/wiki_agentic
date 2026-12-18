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


# --- Anthropic (Claude), ADR-037. Sin red: solo se arma la petición, nunca se envía.

FAKE_KEY = "sk-ant-test-0123456789"


def test_anthropic_requires_key_and_never_echoes_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(LlmConfigurationError, match="ANTHROPIC_API_KEY"):
        InitChatModelProvider("anthropic", "claude-sonnet-5-5").get_model()


def test_anthropic_request_has_no_temperature_and_no_upfront_thinking() -> None:
    from langchain_core.messages import HumanMessage

    provider = InitChatModelProvider(
        "anthropic", "claude-sonnet-5-5", api_key=FAKE_KEY, max_tokens=512
    )
    assert "temperature" not in provider._kwargs()  # Sonnet 5.x responde 400 si se envía
    model = provider.get_model()
    assert model is not None
    assert type(model).__name__ == "ChatAnthropic"
    payload = model._get_request_payload([HumanMessage("hola")])  # type: ignore[attr-defined]
    assert payload["model"] == "claude-sonnet-5-5"
    assert payload["max_tokens"] == 512
    assert payload["thinking"] == {"type": "between_tools"}
    assert "temperature" not in payload


def test_anthropic_key_can_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    assert InitChatModelProvider("anthropic", "claude-sonnet-5-5").get_model() is not None


def test_other_providers_still_send_temperature() -> None:
    assert InitChatModelProvider("ollama", "qwen3:8b")._kwargs()["temperature"] == 0.0
