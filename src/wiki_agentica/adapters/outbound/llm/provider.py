"""Proveedor LLM agnóstico vía ``init_chat_model`` (ADR-009, ADR-016).

Groq y Ollama exponen APIs compatibles con OpenAI: se usan con ``langchain-openai`` cambiando
``base_url`` (sin dependencias nuevas).
"""

from __future__ import annotations

import os
from typing import Any

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

GROQ_URL = "https://api.groq.com/openai/v1"
OLLAMA_URL = "http://127.0.0.1:11434/v1"


class LlmConfigurationError(Exception):
    pass


class InitChatModelProvider:
    """Implementa ``ChatModelProvider``."""

    def __init__(
        self,
        provider: str,
        model: str,
        *,
        base_url: str | None = None,
        temperature: float = 0.0,
        timeout_s: float = 120.0,
        reasoning_effort: str | None = None,
        api_key: str | None = None,
        max_retries: int = 6,
        max_tokens: int | None = None,
    ) -> None:
        self.provider = provider
        self.model = model
        self.base_url = base_url
        self.temperature = temperature
        self.timeout_s = timeout_s
        self.reasoning_effort = reasoning_effort
        self.api_key = api_key
        self.max_retries = max_retries
        self.max_tokens = max_tokens
        self._cached: BaseChatModel | None = None

    @property
    def configured(self) -> bool:
        return self.provider != "none" and bool(self.model)

    def _kwargs(self) -> dict[str, Any]:
        common: dict[str, Any] = {
            "temperature": self.temperature,
            "timeout": self.timeout_s,
            "max_retries": self.max_retries,
        }
        if self.max_tokens:  # tope por respuesta: corta generaciones desbocadas
            common["max_tokens"] = self.max_tokens
        match self.provider:
            case "groq":
                key = self.api_key or os.environ.get("GROQ_API_KEY")
                if not key:
                    raise LlmConfigurationError("falta GROQ_API_KEY")
                return (
                    common
                    | {
                        "model_provider": "openai",
                        "base_url": self.base_url or GROQ_URL,
                        "api_key": key,
                    }
                    # gpt-oss en Groq admite reasoning_effort: low | medium | high
                    | ({"reasoning_effort": self.reasoning_effort} if self.reasoning_effort else {})
                )
            case "ollama":
                # Modelos con "thinking" (qwen3…) gastan minutos razonando en CPU; Ollama ≥ 0.12
                # lo desactiva con reasoning_effort="none" en su API compatible con OpenAI.
                return common | {
                    "model_provider": "openai",
                    "base_url": self.base_url or OLLAMA_URL,
                    "api_key": "ollama",
                    "reasoning_effort": self.reasoning_effort or "none",
                }
            case "openai":
                return (
                    common
                    | {"model_provider": "openai"}
                    | ({"base_url": self.base_url} if self.base_url else {})
                )
            case "anthropic":
                return common | {"model_provider": "anthropic"}
            case "azure_openai":
                return common | {"model_provider": "azure_openai"}
        raise LlmConfigurationError(f"proveedor LLM desconocido: {self.provider}")

    def get_model(self) -> BaseChatModel | None:
        if not self.configured:
            return None
        if self._cached is None:
            try:
                self._cached = init_chat_model(self.model, **self._kwargs())
            except ImportError as exc:
                raise LlmConfigurationError(
                    f"falta el paquete del proveedor {self.provider}: uv sync --extra llm-openai"
                ) from exc
        return self._cached
