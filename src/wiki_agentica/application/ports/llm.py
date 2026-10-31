"""Proveedor de modelo de chat agnóstico (ADR-009)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel


@runtime_checkable
class ChatModelProvider(Protocol):
    @property
    def configured(self) -> bool:
        """``False`` ⇒ modo sin LLM (solo recuperación)."""
        ...

    def get_model(self) -> BaseChatModel | None: ...
