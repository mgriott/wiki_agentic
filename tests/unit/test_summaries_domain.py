"""Resúmenes generados (ADR-030): agrupación en pasajes, ids cortos y validación de citas."""

from __future__ import annotations

from wiki_agentica.domain.models import Chunk, Locator
from wiki_agentica.domain.states import LocatorKind
from wiki_agentica.domain.summaries import (
    DocumentSummaries,
    PassageSummary,
    accepted,
    group_chunks,
    short_id,
    validate_summary,
)


def _chunk(n: int, size: int, section: str = "s0001") -> Chunk:
    text = "x" * size
    return Chunk(
        "DOC-000001", 1, n, section, ("T",), text, 0, size, Locator(LocatorKind.SECTION), "a" * 64
    )


def test_groups_respect_size_and_prefer_section_breaks() -> None:
    chunks = [_chunk(n, 1000) for n in range(10)]
    groups = group_chunks(chunks, max_chars=3000)
    assert [len(g.chunks) for g in groups] == [3, 3, 3, 1]
    assert [g.group_id for g in groups] == ["g001", "g002", "g003", "g004"]
    # cambio de sección pasada la mitad del cupo: se corta ahí
    mixed = [_chunk(0, 1000), _chunk(1, 1000), _chunk(2, 500, "s0002"), _chunk(3, 500, "s0002")]
    assert [len(g.chunks) for g in group_chunks(mixed, 3000)] == [2, 2]
    # un fragmento más grande que el cupo forma su propio pasaje, sin partirse
    assert [len(g.chunks) for g in group_chunks([_chunk(0, 5000), _chunk(1, 10)], 3000)] == [1, 1]


def test_short_ids() -> None:
    assert short_id("DOC-000003@v1#c0051") == "c0051"


def test_validate_keeps_only_passage_citations() -> None:
    allowed = {"c0001": "DOC-000001@v1#c0001", "c0002": "DOC-000001@v1#c0002"}
    words = " ".join(["palabra"] * 30)
    text, cited, problems = validate_summary(
        f"Las almas son Israel [c0002]. {words} [c0001, c0002] y algo inventado [c0099].", allowed
    )
    assert cited == ("DOC-000001@v1#c0002", "DOC-000001@v1#c0001")
    assert "[c0099]" not in text and "[c0001] [c0002]" in text
    assert accepted(problems) and "c0099" in problems[0]


def test_validate_rejects_without_citations_or_wrong_length() -> None:
    allowed = {"c0001": "DOC-000001@v1#c0001"}
    assert not accepted(validate_summary(" ".join(["a"] * 40), allowed)[2])
    assert not accepted(validate_summary("Corto [c0001].", allowed)[2])
    long_text = " ".join(["a"] * 700) + " [c0001]"
    assert not accepted(validate_summary(long_text, allowed)[2])


def test_roundtrip() -> None:
    passage = PassageSummary(
        "g001", ("DOC-000001@v1#c0001",), ("T",), "texto [c0001]", ("DOC-000001@v1#c0001",)
    )
    data = DocumentSummaries(
        "DOC-000001", 1, "b" * 64, "m", "2026-10-28T00:00:00+00:00", passage, (passage,)
    )
    raw = data.to_dict()
    assert raw["generated"] is True
    assert DocumentSummaries.from_dict(raw) == data
