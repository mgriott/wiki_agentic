"""Con un LLM en la nube, el chat no ve documentos confidential/restricted (ADR-033)."""

from __future__ import annotations

from datetime import UTC, datetime

from tests.fakes.stores import (
    InMemoryCorpusStore,
    InMemoryMetadataStore,
    InMemoryRelationStore,
    InMemorySearchIndex,
)
from wiki_agentica.application.chat.query import QueryService
from wiki_agentica.application.ports.search import IndexedDocument
from wiki_agentica.bootstrap.container import CLOUD_PROVIDERS
from wiki_agentica.domain.models import Chunk, Locator
from wiki_agentica.domain.states import (
    WITHHELD_FROM_CLOUD,
    Classification,
    LocatorKind,
    SourceFormat,
    Verification,
)

NOW = datetime(2026, 12, 2, tzinfo=UTC)
PUBLIC_CHUNK = "DOC-000001@v1#c0000"
SECRET_CHUNK = "DOC-000002@v1#c0000"


def _service(withheld: frozenset[Classification]) -> QueryService:
    index = InMemorySearchIndex()
    for doc_id, title, classification in (
        ("DOC-000001", "Manual público", Classification.PUBLIC),
        ("DOC-000002", "Plan reservado", Classification.CONFIDENTIAL),
    ):
        text = f"presupuesto del {title.lower()}"
        chunk = Chunk(
            doc_id, 1, 0, "s0001", (), text, 0, len(text),
            Locator(LocatorKind.PAGES, pages=(1,)), "a" * 64,
        )  # fmt: skip
        index.publish(
            IndexedDocument(
                doc_id, "default", title, 1, SourceFormat.PDF, Verification.VERIFIED, NOW, 1,
                classification=classification,
            ),
            [chunk],
        )  # fmt: skip
    return QueryService(
        index,
        InMemoryRelationStore(),
        InMemoryMetadataStore(),
        InMemoryCorpusStore(),
        withheld=withheld,
    )


def test_cloud_providers_withhold_confidential_and_private_ones_do_not() -> None:
    assert {"groq", "anthropic", "openai", "azure_openai"} <= CLOUD_PROVIDERS
    assert not {"ollama", "none"} & CLOUD_PROVIDERS
    assert {Classification.CONFIDENTIAL, Classification.RESTRICTED} == WITHHELD_FROM_CLOUD


def test_without_withholding_everything_is_visible() -> None:
    service = _service(frozenset())
    ids = {h["doc_id"] for h in service.search_knowledge("default", "presupuesto")}
    assert ids == {"DOC-000001", "DOC-000002"}
    assert len(service.list_documents("default")) == 2


def test_search_and_listing_hide_withheld_documents() -> None:
    service = _service(WITHHELD_FROM_CLOUD)
    hits = service.search_knowledge("default", "presupuesto")
    assert {h["doc_id"] for h in hits} == {"DOC-000001"}
    assert [d["doc_id"] for d in service.list_documents("default")] == ["DOC-000001"]


def test_explicit_doc_ids_cannot_reach_a_withheld_document() -> None:
    service = _service(WITHHELD_FROM_CLOUD)
    assert service.search_knowledge("default", "presupuesto", doc_ids=["DOC-000002"]) == []


def test_reading_a_withheld_document_is_denied_by_id() -> None:
    service = _service(WITHHELD_FROM_CLOUD)
    assert "error" in service.read_passage("default", SECRET_CHUNK)
    assert "error" in service.get_section("default", "DOC-000002", "s0001")
    assert "error" in service.get_document("default", "DOC-000002")
    assert "error" in service.get_overview("default", "DOC-000002")
    assert "error" not in service.read_passage("default", PUBLIC_CHUNK)


def test_named_withheld_document_is_not_recognised() -> None:
    service = _service(WITHHELD_FROM_CLOUD)
    assert service.named_documents("default", "compara el Manual público y el Plan reservado") == [
        "DOC-000001"
    ]
