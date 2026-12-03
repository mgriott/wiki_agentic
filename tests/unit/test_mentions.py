"""Reconocer qué documentos nombra una pregunta (ADR-032)."""

from __future__ import annotations

from datetime import UTC, datetime

from tests.fakes.stores import (
    InMemoryCorpusStore,
    InMemoryMetadataStore,
    InMemoryRelationStore,
    InMemorySearchIndex,
)
from wiki_agentica.application.chat.query import QueryService
from wiki_agentica.application.ports.search import IndexedDocument, SearchQuery
from wiki_agentica.domain.mentions import document_aliases, mentioned_documents, normalize
from wiki_agentica.domain.models import Chunk, Locator
from wiki_agentica.domain.states import LocatorKind, SourceFormat, Verification

NOW = datetime(2026, 12, 2, tzinfo=UTC)


def test_normalize_drops_accents_case_and_punctuation() -> None:
    assert normalize("¿Qué dice «El  Rapto», Señor?") == "que dice el rapto senor"


def test_aliases_use_title_file_stem_and_first_line() -> None:
    aliases = document_aliases("Rapture", "Rapture.pdf", "EL RAPTO")
    assert aliases == {"rapture", "el rapto"}


def test_aliases_skip_short_or_overlong_names() -> None:
    assert document_aliases("Hoja", "x.pdf", "# ") == frozenset()
    assert document_aliases("a" * 120, "a.pdf") == frozenset()


def test_mentioned_documents_in_order_of_appearance() -> None:
    aliases = {
        "DOC-000001": document_aliases("Rapture", "Rapture.pdf", "EL RAPTO"),
        "DOC-000003": document_aliases("El Quinto Sello", "x.pdf", "EL QUINTO SELLO"),
    }
    question = "¿Qué dicen El Quinto Sello y El Rapto sobre los sellos?"
    assert mentioned_documents(question, aliases) == ["DOC-000003", "DOC-000001"]


def test_a_bare_word_does_not_name_a_document_with_an_article() -> None:
    aliases = {"DOC-000001": document_aliases("Rapture", "Rapture.pdf", "EL RAPTO")}
    assert mentioned_documents("¿Qué rapto ocurrió cuando Jesús murió?", aliases) == []


def _chunk(doc: str, ordinal: int, text: str) -> Chunk:
    return Chunk(
        doc,
        1,
        ordinal,
        "s0001",
        (),
        text,
        0,
        len(text),
        Locator(LocatorKind.PAGES, pages=(1,)),
        "a" * 64,
    )


def _service() -> QueryService:
    index = InMemorySearchIndex()
    for doc_id, title, name, first, body in (
        ("DOC-000001", "Rapture", "Rapture.pdf", "EL RAPTO", "sellos abiertos"),
        (
            "DOC-000003",
            "El Quinto Sello",
            "q.pdf",
            "EL QUINTO SELLO",
            "sellos sellos sellos sellos",
        ),
    ):
        index.publish(
            IndexedDocument(
                doc_id,
                "default",
                title,
                1,
                SourceFormat.PDF,
                Verification.VERIFIED,
                NOW,
                2,
                original_name=name,
            ),
            [_chunk(doc_id, 0, first), *(_chunk(doc_id, i, body) for i in range(1, 4))],
        )
    return QueryService(
        index, InMemoryRelationStore(), InMemoryMetadataStore(), InMemoryCorpusStore()
    )


def test_search_covers_every_named_document() -> None:
    service = _service()

    question = "El Rapto y El Quinto Sello sellos"
    raw = service.index.search(SearchQuery("default", question, 2))
    assert {h.doc_id for h in raw} == {"DOC-000003"}  # sin cobertura, un solo documento
    hits = service.search_knowledge("default", question, top_k=2)
    assert {h["doc_id"] for h in hits} == {"DOC-000001", "DOC-000003"}


def test_one_named_document_leads_but_excludes_nothing() -> None:
    service = _service()
    question = "sellos según El Rapto"
    assert service.named_documents("default", question) == ["DOC-000001"]
    hits = service.search_knowledge("default", question, top_k=3)
    assert hits[0]["doc_id"] == "DOC-000001"  # el documento nombrado va primero
    assert {h["doc_id"] for h in hits} == {"DOC-000001", "DOC-000003"}  # y no excluye al otro


def test_a_short_name_that_opens_the_title_names_the_document() -> None:
    aliases = {
        "DOC-000004": document_aliases(
            "EL FUTURO HOGAR DEL NOVIO CELESTIAL Y LA NOVIA TERRENAL", "x.pdf", ""
        )
    }
    assert mentioned_documents("orden de eventos luego del rapto ? en futuro hogar", aliases) == [
        "DOC-000004"
    ]
    # una frase del medio del título («la novia») no nombra el documento
    assert mentioned_documents("que es la novia", aliases) == []
    assert mentioned_documents("la novia del futuro hogar", aliases) == ["DOC-000004"]


def test_del_rapto_does_not_name_el_rapto() -> None:
    aliases = {"DOC-000001": document_aliases("Rapture", "Rapture.pdf", "EL RAPTO")}
    assert mentioned_documents("orden de eventos luego del rapto", aliases) == []


def test_explicit_doc_ids_are_respected() -> None:
    service = _service()
    hits = service.search_knowledge(
        "default", "El Rapto y El Quinto Sello sellos", top_k=3, doc_ids=["DOC-000003"]
    )
    assert {h["doc_id"] for h in hits} == {"DOC-000003"}


def test_a_sentence_from_the_body_is_not_a_document_name() -> None:
    """Regresión: la primera línea de un documento puede ser una oración, no un título."""
    aliases = {
        "DOC-000002": document_aliases(
            "Informe anual", "informe_anual.docx", "La facturación alcanzó 1250 millones en 2024."
        )
    }
    assert mentioned_documents("¿Cuál fue la facturación?", aliases) == []
    assert mentioned_documents("¿Qué dice el informe anual?", aliases) == ["DOC-000002"]


def test_two_words_only_name_a_long_title() -> None:
    short = {"D": document_aliases("Guía de uso", "g.pdf", "")}
    assert mentioned_documents("necesito la guia", short) == []  # 2 de 3 palabras: no alcanza
