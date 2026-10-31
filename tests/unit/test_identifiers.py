from __future__ import annotations

import pytest

from wiki_agentica.domain.errors import InvalidIdentifierError
from wiki_agentica.domain.identifiers import (
    ChunkRef,
    find_chunk_ids,
    format_chunk_id,
    format_doc_id,
    format_section_id,
    is_job_id,
    is_section_id,
    parse_chunk_id,
    parse_doc_id,
)


def test_doc_id_roundtrip() -> None:
    assert format_doc_id(1) == "DOC-000001"
    assert parse_doc_id("DOC-000042") == 42
    assert format_doc_id(1_234_567) == "DOC-1234567"


@pytest.mark.parametrize("bad", ["DOC-1", "doc-000001", "DOC-00000A", ""])
def test_invalid_doc_id(bad: str) -> None:
    with pytest.raises(InvalidIdentifierError):
        parse_doc_id(bad)


def test_chunk_id_roundtrip() -> None:
    chunk_id = format_chunk_id("DOC-000001", 1, 3)
    assert chunk_id == "DOC-000001@v1#c0003"
    assert parse_chunk_id(chunk_id) == ChunkRef("DOC-000001", 1, 3)
    assert str(parse_chunk_id(chunk_id)) == chunk_id


@pytest.mark.parametrize(
    ("doc_id", "version", "ordinal"), [("DOC-1", 1, 1), ("DOC-000001", 0, 1), ("DOC-000001", 1, -1)]
)
def test_invalid_chunk_parts(doc_id: str, version: int, ordinal: int) -> None:
    with pytest.raises(InvalidIdentifierError):
        format_chunk_id(doc_id, version, ordinal)


def test_find_chunk_ids_in_answer_preserves_order_and_dedups() -> None:
    text = (
        "Según [DOC-000002@v1#c0007] y [DOC-000001@v2#c0001], "
        "reiterado en [DOC-000002@v1#c0007]; [DOC-1@v1#c1] no es válido."
    )
    assert find_chunk_ids(text) == ["DOC-000002@v1#c0007", "DOC-000001@v2#c0001"]


def test_section_and_job_ids() -> None:
    assert format_section_id(1) == "s0001"
    assert is_section_id("s0001")
    assert not is_section_id("x0001")
    assert is_job_id("JOB-01JABCDEFGHJKMNPQRSTVWXYZ0")
    assert not is_job_id("JOB-123")
