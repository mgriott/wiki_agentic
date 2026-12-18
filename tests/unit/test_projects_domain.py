from __future__ import annotations

import pytest

from wiki_agentica.domain.errors import ProjectValidationError
from wiki_agentica.domain.projects import (
    FIXED_RULES,
    MAX_CONTEXT,
    clean_doc_ids,
    clean_note,
    clean_policy_fields,
    clean_project_fields,
    default_thread_title,
    fit_lines,
)


def test_project_fields_are_trimmed_and_validated() -> None:
    name, topic, context, docs = clean_project_fields(
        "  Tesis ", " tema ", "  contexto ", ["DOC-000002", "DOC-000001", "DOC-000002"]
    )
    assert (name, topic, context) == ("Tesis", "tema", "contexto")
    assert docs == ("DOC-000002", "DOC-000001")  # sin duplicados, conserva el orden


@pytest.mark.parametrize(
    ("name", "context", "docs"),
    [
        ("", "", ["DOC-000001"]),  # nombre obligatorio
        ("x", "c" * (MAX_CONTEXT + 1), ["DOC-000001"]),  # contexto demasiado largo
        ("x", "", []),  # al menos un documento
        ("x", "", ["no-es-un-doc"]),  # formato inválido
    ],
)
def test_invalid_projects_are_rejected(name: str, context: str, docs: list[str]) -> None:
    with pytest.raises(ProjectValidationError):
        clean_project_fields(name, "", context, docs)


def test_policy_and_note_limits() -> None:
    assert clean_policy_fields(" A ", " responde breve ") == ("A", "responde breve")
    with pytest.raises(ProjectValidationError):
        clean_policy_fields("", "texto")
    with pytest.raises(ProjectValidationError):
        clean_policy_fields("t", "x" * 1001)
    with pytest.raises(ProjectValidationError):
        clean_note("   ")
    assert clean_doc_ids(["DOC-000007"]) == ("DOC-000007",)


def test_thread_title_is_one_short_line() -> None:
    assert default_thread_title("hola\n  mundo") == "hola mundo"
    assert len(default_thread_title("a " * 200)) <= 80


def test_fit_lines_keeps_order_and_stops_at_the_limit() -> None:
    assert fit_lines(["aaaa", "bbbb", "cccc"], 10) == ["aaaa", "bbbb"]
    assert fit_lines([], 10) == []


def test_fixed_rules_are_unique_and_documented() -> None:
    ids = [r.id for r in FIXED_RULES]
    assert len(ids) == len(set(ids)) and "only-wiki" in ids
    assert all(r.description and r.enforcement for r in FIXED_RULES)
