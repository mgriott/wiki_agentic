from __future__ import annotations

from wiki_agentica.domain.models import Locator, SearchHit
from wiki_agentica.domain.relations import (
    EXPLICIT_LINK,
    LEXICAL_SIMILARITY,
    explicit_links,
    lexical_neighbours,
    similarity_query,
)
from wiki_agentica.domain.states import LocatorKind, Verification


def test_explicit_links_only_to_known_other_docs() -> None:
    md = (
        "Ver [manual](knowledge/DOC-000002.md#s0003), [yo](DOC-000001.md), "
        "[otro](<DOC-000002.md>), [inexistente](DOC-000099.md) y DOC-000003 sin enlace."
    )
    rels = explicit_links("DOC-000001", md, {"DOC-000001", "DOC-000002", "DOC-000003"})
    assert [(r.dst_doc, r.kind) for r in rels] == [("DOC-000002", EXPLICIT_LINK)]
    assert "knowledge/DOC-000002.md" in rels[0].evidence


def test_similarity_query_dedups_terms() -> None:
    q = similarity_query("Informe anual 2024", ["Informe anual", "Ventas por región", "de"])
    assert q == "Informe anual 2024 Ventas por región"


def _hit(doc: str, score: float) -> SearchHit:
    return SearchHit(
        f"{doc}@v1#c0000",
        doc,
        "t",
        (),
        "",
        score,
        Locator(LocatorKind.SECTION),
        Verification.VERIFIED,
    )


def test_lexical_neighbours_aggregate_and_exclude_self() -> None:
    hits = [
        _hit("DOC-000001", 9),
        _hit("DOC-000002", 1),
        _hit("DOC-000003", 2),
        _hit("DOC-000002", 1.5),
        _hit("DOC-000004", 0.1),
        _hit("DOC-000005", 0.2),
    ]
    rels = lexical_neighbours("DOC-000001", hits, limit=3)
    assert [(r.dst_doc, r.kind) for r in rels] == [
        ("DOC-000002", LEXICAL_SIMILARITY),
        ("DOC-000003", LEXICAL_SIMILARITY),
        ("DOC-000005", LEXICAL_SIMILARITY),
    ]
    assert rels[0].evidence == "bm25=2.500"


def test_wikilinks_by_id_alias_section_and_title() -> None:
    titles = {"plan de logística": "DOC-000003", "manual": "DOC-000004"}
    md = (
        "Ver [[DOC-000002|el informe]] y [[Plan  de Logística#Costes]].\n"
        "![[knowledge/DOC-000004.md]] incrustado, [[Desconocido]] y [[DOC-000001]] (yo).\n"
        "`[[DOC-000005]]` en código no cuenta.\n\n"
        "```\n[[DOC-000006]]\n```\n"
    )
    known = {f"DOC-00000{i}" for i in range(1, 7)}
    rels = explicit_links("DOC-000001", md, known, titles)
    assert [r.dst_doc for r in rels] == ["DOC-000002", "DOC-000003", "DOC-000004"]
    assert all(r.kind == EXPLICIT_LINK for r in rels)
    assert rels[1].evidence == "[[Plan  de Logística#Costes]]"


def test_markdown_and_wikilinks_keep_order_without_duplicates() -> None:
    md = "[[DOC-000003]] luego [a](DOC-000002.md) y otra vez [b](DOC-000003.md)"
    rels = explicit_links("DOC-000001", md, {"DOC-000002", "DOC-000003"})
    assert [r.dst_doc for r in rels] == ["DOC-000003", "DOC-000002"]
