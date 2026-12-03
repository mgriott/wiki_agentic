"""Qué lee la búsqueda previa (ADR-025/030)."""

from __future__ import annotations

from wiki_agentica.application.chat.prefetch import most_cited, plan_reads

A, B, C = "DOC-000001@v1#c0001", "DOC-000001@v1#c0002", "DOC-000001@v1#c0003"


def test_most_cited_orders_by_frequency_then_appearance() -> None:
    summary = {"summary": f"x [{B}] y [{A}] z [{A}] w [{C}]", "read_to_cite": [B, A, C]}
    assert most_cited(summary) == [A, B, C]


def test_summaries_add_reads_without_displacing_bm25() -> None:
    doc = {"level": "document", "summary": f"[{B}]", "read_to_cite": [B]}
    passage = {"level": "passage", "summary": f"[{A}] [{C}] [{C}]", "read_to_cite": [A, C]}
    # se leen los más citados de la ficha más específica (el pasaje), sin repetir los de BM25
    assert plan_reads([A, B], [doc, passage], 1) == ([A], [C])
    assert plan_reads([B], [doc, passage], 1) == ([B], [C, A])
    assert plan_reads([A, B], [doc], 1) == ([A], [B])  # solo ficha del documento
    assert plan_reads([A, B], [], 2) == ([A, B], [])


def test_balance_alternates_between_named_documents() -> None:
    from wiki_agentica.application.chat.prefetch import balance

    ranked = [
        "DOC-000003@v1#c0001",
        "DOC-000003@v1#c0002",
        "DOC-000001@v1#c0009",
        "DOC-000004@v1#c0004",
        "DOC-000003@v1#c0001",  # repetido: se ignora
    ]
    assert balance(ranked, ["DOC-000001", "DOC-000003"]) == [
        "DOC-000001@v1#c0009",
        "DOC-000003@v1#c0001",
        "DOC-000003@v1#c0002",
        "DOC-000004@v1#c0004",  # no nombrado: al final
    ]
