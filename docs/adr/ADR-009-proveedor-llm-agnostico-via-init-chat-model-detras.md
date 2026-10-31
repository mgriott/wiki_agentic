# ADR-009 — Proveedor LLM agnóstico vía init_chat_model detrás de un puerto; modo sin LLM (solo recuperación) para pruebas y operación degradada

- **Estado:** aceptada (brief §7)
- **Fecha:** 2026-10-15

## Decisión

Proveedor LLM **agnóstico** vía `init_chat_model` detrás de un puerto; modo **sin LLM** (solo recuperación) para pruebas y operación degradada.

## Motivo

Cambiar entre Anthropic, Azure OpenAI u Ollama por configuración.

## Alternativa descartada

SDK de un proveedor acoplado.
