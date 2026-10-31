from __future__ import annotations

import json

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage

from wiki_agentica.application.chat.budget import compact_turn, fit_result


def _size(value: object) -> int:
    return len(json.dumps(value, ensure_ascii=False))


def test_small_results_untouched() -> None:
    assert fit_result([{"a": 1}], 100) == [{"a": 1}]


def test_lists_drop_tail_items() -> None:
    hits = [{"chunk_id": f"DOC-000001@v1#c{i:04d}", "snippet": "x" * 300} for i in range(10)]
    out = fit_result(hits, 1500)
    assert 1 <= len(out) < 10 and _size(out) <= 1500
    assert out[0]["chunk_id"] == "DOC-000001@v1#c0000"  # se conservan los mejores


def test_sections_omit_chunks_and_say_so() -> None:
    section = {
        "doc_id": "DOC-000001",
        "chunks": [
            {"chunk_id": f"DOC-000001@v1#c{i:04d}", "content": "y" * 1500} for i in range(8)
        ],
    }
    out = fit_result(section, 5000)
    assert _size(out) <= 5000
    assert len(out["chunks"]) < 8
    assert out["omitted_chunk_ids"][-1] == "DOC-000001@v1#c0007"


def test_single_huge_chunk_is_shortened() -> None:
    section = {
        "doc_id": "D",
        "chunks": [{"chunk_id": "DOC-000001@v1#c0000", "content": "z" * 20000}],
    }
    out = fit_result(section, 3000)
    assert _size(out) <= 3000 + 100
    assert out["chunks"][0]["content"].endswith("[recortado por presupuesto de contexto]")


def test_compact_turn_keeps_chunk_ids_and_last_result() -> None:
    big = json.dumps([{"chunk_id": "DOC-000001@v1#c0001", "content": "x" * 5000}])
    turn: list[AnyMessage] = [
        HumanMessage("pregunta"),
        AIMessage("", tool_calls=[{"name": "t", "args": {}, "id": "1"}]),
        ToolMessage(big, tool_call_id="1", name="t"),
        AIMessage("", tool_calls=[{"name": "t", "args": {}, "id": "2"}]),
        ToolMessage(big, tool_call_id="2", name="t"),
    ]
    out = compact_turn(turn, 6000)
    assert "compactado" in str(out[2].content)
    assert "DOC-000001@v1#c0001" in str(out[2].content)
    assert out[4].content == big  # el último resultado queda intacto
    compacted = out[2]
    assert isinstance(compacted, ToolMessage)
    assert compacted.tool_call_id == "1"  # se preserva el emparejamiento con la llamada
