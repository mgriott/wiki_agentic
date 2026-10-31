"""Presupuesto de contexto del agente.

Los proveedores con límites estrictos (p. ej. Groq gratuito: 8 000 tokens por minuto) rechazan
peticiones grandes. Se acota cada resultado de herramienta y se compactan los resultados viejos
del turno, conservando sus ``chunk_id`` para que las citas sigan siendo posibles.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AnyMessage, ToolMessage

from wiki_agentica.domain.identifiers import find_chunk_ids

TRUNCATION_NOTE = "… [recortado por presupuesto de contexto]"


def _size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False))


def fit_result(result: Any, max_chars: int) -> Any:
    """Recorta un resultado de herramienta a ``max_chars`` (JSON) sin romper su estructura."""
    if _size(result) <= max_chars:
        return result
    if isinstance(result, list):
        items = list(result)
        while len(items) > 1 and _size(items) > max_chars:
            items.pop()
        return items if _size(items) <= max_chars else [_shrink(items[0], max_chars)]
    if isinstance(result, dict) and isinstance(result.get("chunks"), list):
        out = dict(result)
        chunks = list(out["chunks"])
        omitted: list[str] = []
        while len(chunks) > 1 and _size({**out, "chunks": chunks}) > max_chars:
            omitted.insert(0, chunks.pop()["chunk_id"])
        if omitted:
            out["omitted_chunk_ids"] = omitted
            out["note"] = (
                "Sección larga: se omitieron fragmentos. Léelos con read_passage(chunk_id) "
                "o busca dentro del documento con search_knowledge(doc_ids=[...])."
            )
        out["chunks"] = chunks
        if _size(out) > max_chars and chunks:
            budget = max(200, max_chars - _size({**out, "chunks": []}) - 200)
            out["chunks"] = [_shrink(chunks[0], budget)]
        return out
    return _shrink(result, max_chars)


def _shrink(item: Any, max_chars: int) -> Any:
    """Acorta el campo de texto más largo de un dict (content/snippet/beginning)."""
    if not isinstance(item, dict):
        text = json.dumps(item, ensure_ascii=False)
        return text[:max_chars] + TRUNCATION_NOTE
    out = dict(item)
    for key in ("content", "beginning", "snippet", "text"):
        if isinstance(out.get(key), str) and _size(out) > max_chars:
            excess = _size(out) - max_chars + len(TRUNCATION_NOTE)
            keep = max(100, len(out[key]) - excess)
            out[key] = out[key][:keep] + TRUNCATION_NOTE
    return out


def compact_turn(messages: Sequence[AnyMessage], max_chars: int) -> list[AnyMessage]:
    """Si los mensajes del turno exceden ``max_chars``, resume los resultados de herramientas
    más antiguos (conservando sus chunk_ids), dejando intacto el último."""
    out = list(messages)
    total = sum(len(str(m.content)) for m in out)
    tool_positions = [i for i, m in enumerate(out) if isinstance(m, ToolMessage)]
    for i in tool_positions[:-1]:
        if total <= max_chars:
            break
        message = out[i]
        assert isinstance(message, ToolMessage)
        ids = find_chunk_ids(str(message.content))
        summary = (
            "[Resultado anterior compactado para ahorrar contexto. "
            f"chunk_ids que contenía (puedes citarlos): {', '.join(ids) or 'ninguno'}]"
        )
        total -= len(str(message.content)) - len(summary)
        out[i] = ToolMessage(summary, tool_call_id=message.tool_call_id, name=message.name)
    return out
