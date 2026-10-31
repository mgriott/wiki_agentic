"""Índice FTS5/BM25 contra el puerto SearchIndex (§17, aceptación de E4)."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from wiki_agentica.adapters.outbound.sqlite.connection import Database
from wiki_agentica.adapters.outbound.sqlite.fts_index import MIGRATIONS, Fts5SearchIndex
from wiki_agentica.application.ports import SearchIndex
from wiki_agentica.application.ports.search import IndexedDocument, SearchQuery
from wiki_agentica.domain.models import Chunk, Locator
from wiki_agentica.domain.states import Classification, LocatorKind, SourceFormat, Verification

NOW = datetime(2026, 10, 15, 12, 0, tzinfo=UTC)
SHA = "a" * 64


def _chunk(
    doc_id: str,
    ordinal: int,
    content: str,
    *,
    version: int = 1,
    section: str = "s0001",
    heading: tuple[str, ...] = ("Informe",),
    pages: tuple[int, ...] = (1,),
) -> Chunk:
    return Chunk(
        doc_id,
        version,
        ordinal,
        section,
        heading,
        content,
        0,
        len(content),
        Locator(LocatorKind.PAGES, pages=pages),
        SHA,
    )


def _doc(
    doc_id: str,
    title: str,
    ws: str = "default",
    version: int = 1,
    verification: Verification = Verification.VERIFIED,
    n: int = 1,
) -> IndexedDocument:
    return IndexedDocument(doc_id, ws, title, version, SourceFormat.PDF, verification, NOW, n)


@pytest.fixture
def index(tmp_path: Path) -> Fts5SearchIndex:
    idx = Fts5SearchIndex(Database(tmp_path / "index.sqlite", MIGRATIONS))
    idx.publish(
        _doc("DOC-000001", "Informe anual", n=3),
        [
            _chunk("DOC-000001", 0, "La facturación consolidada alcanzó 1250 millones."),
            _chunk("DOC-000001", 1, "El margen operativo fue del 18 por ciento.", pages=(2,)),
            _chunk(
                "DOC-000001",
                2,
                "Costes logísticos <!-- image --> en descenso.",
                section="s0002",
                heading=("Informe", "Costes"),
                pages=(3,),
            ),
        ],
    )
    idx.publish(
        _doc("DOC-000002", "Manual de compras", verification=Verification.UNVERIFIED),
        [
            _chunk("DOC-000002", 0, "Procedimiento de compras y facturación de proveedores."),
        ],
    )
    idx.publish(
        _doc("DOC-000003", "Secreto", ws="otro"),
        [
            _chunk("DOC-000003", 0, "Facturación confidencial de otro workspace."),
        ],
    )
    return idx


def test_port(index: Fts5SearchIndex) -> None:
    assert isinstance(index, SearchIndex)


def test_bm25_ranking_snippet_and_traceability(index: Fts5SearchIndex) -> None:
    hits = index.search(SearchQuery("default", "facturación consolidada"))
    assert [h.chunk_id for h in hits][:2] == ["DOC-000001@v1#c0000", "DOC-000002@v1#c0000"]
    top = hits[0]
    assert top.score > hits[1].score > 0
    assert "[facturación]" in top.snippet.lower() or "[facturacion]" in top.snippet.lower()
    assert top.title == "Informe anual"
    assert top.heading_path == ("Informe",)
    assert top.locator.pages == (1,)
    assert hits[1].verification is Verification.UNVERIFIED


def test_diacritics_and_case_insensitive(index: Fts5SearchIndex) -> None:
    assert index.search(SearchQuery("default", "FACTURACION"))
    assert index.search(SearchQuery("default", "logisticos"))[0].locator.pages == (3,)


def test_title_and_headings_are_searchable(index: Fts5SearchIndex) -> None:
    assert index.search(SearchQuery("default", "manual"))[0].doc_id == "DOC-000002"
    assert index.search(SearchQuery("default", "costes", top_k=1))[0].chunk_id.endswith("c0002")


def test_image_placeholder_not_indexed(index: Fts5SearchIndex) -> None:
    assert index.search(SearchQuery("default", "image")) == []


def test_workspace_isolation_and_filters(index: Fts5SearchIndex) -> None:
    assert all(
        h.doc_id != "DOC-000003" for h in index.search(SearchQuery("default", "facturación"))
    )
    only = index.search(SearchQuery("default", "facturación", doc_ids=("DOC-000002",)))
    assert [h.doc_id for h in only] == ["DOC-000002"]
    assert index.search(SearchQuery("default", "margen ventas", mode="and")) == []
    assert len(index.search(SearchQuery("default", "margen ventas", mode="or"))) == 1


@pytest.mark.parametrize("raw", ['"', "(", "a:b", "-x", "*", "NEAR(", '"unbalanced', "ñ'; DROP"])
def test_special_characters_never_fail(index: Fts5SearchIndex, raw: str) -> None:
    index.search(SearchQuery("default", raw))


def test_sections_chunks_and_listing(index: Fts5SearchIndex) -> None:
    section = index.get_section("default", "DOC-000001", "s0001")
    assert section is not None
    assert section.chunk_ids == ("DOC-000001@v1#c0000", "DOC-000001@v1#c0001")
    assert section.locator.pages == (1, 2)
    assert "18 por ciento" in section.content
    assert index.get_section("otro", "DOC-000001", "s0001") is None
    chunks = index.get_chunks("default", ["DOC-000001@v1#c0002", "DOC-000003@v1#c0000"])
    assert [c.chunk_id for c in chunks] == ["DOC-000001@v1#c0002"]  # el otro es de otro ws
    assert [d.doc_id for d in index.list_documents("default")] == ["DOC-000001", "DOC-000002"]
    assert index.count_documents("default") == 2
    assert index.document_outline("default", "DOC-000001") == [
        ("s0001", ("Informe",)),
        ("s0002", ("Informe", "Costes")),
    ]


def test_republish_is_atomic_and_replaces_version(index: Fts5SearchIndex) -> None:
    with pytest.raises(ValueError):  # un fragmento ajeno aborta toda la publicación
        index.publish(
            _doc("DOC-000001", "Informe anual", version=2),
            [
                _chunk("DOC-000001", 0, "versión dos de ventas", version=2),
                _chunk("DOC-000009", 1, "intruso"),
            ],
        )
    assert index.search(SearchQuery("default", "margen"))  # v1 sigue intacta
    index.publish(
        _doc("DOC-000001", "Informe anual", version=2),
        [
            _chunk("DOC-000001", 0, "versión dos de ventas", version=2),
        ],
    )
    assert index.search(SearchQuery("default", "margen")) == []
    assert index.search(SearchQuery("default", "ventas"))[0].chunk_id == "DOC-000001@v2#c0000"


def test_readers_never_see_mixed_versions(tmp_path: Path) -> None:
    idx = Fts5SearchIndex(Database(tmp_path / "i.sqlite", MIGRATIONS))
    stop = threading.Event()
    seen: set[frozenset[int]] = set()

    def reader() -> None:
        while not stop.is_set():
            hits = idx.search(SearchQuery("default", "dato", top_k=100))
            if hits:
                seen.add(frozenset(int(h.chunk_id.split("@v")[1].split("#")[0]) for h in hits))

    thread = threading.Thread(target=reader)
    thread.start()
    for version in range(1, 30):
        chunks = [_chunk("DOC-000001", i, f"dato {i}", version=version) for i in range(20)]
        idx.publish(_doc("DOC-000001", "D", version=version, n=20), chunks)
    stop.set()
    thread.join()
    assert seen and all(len(versions) == 1 for versions in seen)


def test_stem_expansion_matches_inflections_and_keeps_exact_first(index: Fts5SearchIndex) -> None:
    from wiki_agentica.adapters.outbound.text.stemming import build_expander

    query = SearchQuery("default", "costo logístico", 5)
    assert (
        index.search(query) == []
    )  # sin expansión: "costo" ≠ "costes", "logístico" ≠ "logísticos"
    index.expand = build_expander("snowball")
    hits = index.search(query)
    assert [h.chunk_id for h in hits] == ["DOC-000001@v1#c0002"]
    assert hits[0].section_id == "s0002"
    # el término exacto suma más que la sola coincidencia por prefijo
    exact = index.search(SearchQuery("default", "facturación consolidada", 5))
    assert exact[0].chunk_id == "DOC-000001@v1#c0000"
    assert index.search(SearchQuery("otro", "costo logístico", 5)) == []  # aislamiento intacto


def test_document_filters_and_original_name(tmp_path: Path) -> None:
    idx = Fts5SearchIndex(Database(tmp_path / "index.sqlite", MIGRATIONS))
    docs = [
        ("DOC-000001", SourceFormat.PDF, Classification.INTERNAL, NOW, "informe.pdf"),
        ("DOC-000002", SourceFormat.MARKDOWN, Classification.PUBLIC, NOW, "nota.md"),
        (
            "DOC-000003",
            SourceFormat.PDF,
            Classification.CONFIDENTIAL,
            (NOW + timedelta(days=10)).astimezone(timezone(timedelta(hours=-3))),
            "plan.pdf",
        ),
    ]
    for doc_id, fmt, cls, at, name in docs:
        idx.publish(
            IndexedDocument(
                doc_id, "default", doc_id, 1, fmt, Verification.VERIFIED, at, 1, cls, name
            ),
            [_chunk(doc_id, 0, "presupuesto anual de logística")],
        )

    def ids(**filters: object) -> list[str]:
        query = SearchQuery("default", "presupuesto", **filters)  # type: ignore[arg-type]
        return sorted(h.doc_id for h in idx.search(query))

    assert ids() == ["DOC-000001", "DOC-000002", "DOC-000003"]
    assert ids(formats=(SourceFormat.PDF,)) == ["DOC-000001", "DOC-000003"]
    assert ids(classifications=(Classification.PUBLIC, Classification.INTERNAL)) == [
        "DOC-000001",
        "DOC-000002",
    ]
    assert ids(published_after=NOW + timedelta(days=1)) == ["DOC-000003"]
    # DOC-000003 se guardó como "…T09:00:00-03:00" (12:00 UTC). Como texto sería anterior a
    # "…T11:00:00+00:00"; como instante es posterior y debe entrar.
    assert ids(published_after=NOW + timedelta(days=10, hours=-1)) == ["DOC-000003"]
    assert ids(published_before=NOW + timedelta(days=1)) == ["DOC-000001", "DOC-000002"]
    assert ids(formats=(SourceFormat.PDF,), classifications=(Classification.PUBLIC,)) == []
    hit = idx.search(SearchQuery("default", "presupuesto", doc_ids=("DOC-000002",)))[0]
    assert hit.original_name == "nota.md"
    listed = {d.doc_id: d for d in idx.list_documents("default")}
    assert listed["DOC-000003"].classification is Classification.CONFIDENTIAL


def test_index_migration_keeps_existing_documents(tmp_path: Path) -> None:
    path = tmp_path / "index.sqlite"
    old = Fts5SearchIndex(Database(path, MIGRATIONS[:1]))  # índice creado antes de ADR-027
    with old.db.transaction() as conn:
        conn.execute(
            "INSERT INTO indexed_documents VALUES (?,?,?,?,?,?,?,?)",
            ("DOC-000001", "default", "Viejo", 1, "pdf", "verified", NOW.isoformat(), 0),
        )
    old.db.close()
    new = Fts5SearchIndex(Database(path, MIGRATIONS))
    (doc,) = new.list_documents("default")
    assert doc.classification.value == "internal" and doc.original_name == ""


def test_flat_scores_fall_back_to_content_only(tmp_path: Path) -> None:
    """Si los términos solo están en el título común, todos empatan: se puntúa por contenido."""
    idx = Fts5SearchIndex(Database(tmp_path / "index.sqlite", MIGRATIONS))
    texts = [
        "Introducción y saludos a la congregación.",
        "Las almas bajo el altar son Israel. El quinto sello lo muestra.",
        "Anuncios y despedida.",
    ]
    idx.publish(
        _doc("DOC-000001", "El Quinto Sello", n=3),
        [_chunk("DOC-000001", n, t) for n, t in enumerate(texts)],
    )
    hits = idx.search(SearchQuery("default", "¿qué es el quinto sello?"))
    assert hits[0].chunk_id == "DOC-000001@v1#c0001"
    # sin empate (el término distingue) se mantiene el ranking normal con título y encabezados
    assert idx.search(SearchQuery("default", "congregación"))[0].chunk_id == "DOC-000001@v1#c0000"


def test_summaries_layer(tmp_path: Path) -> None:
    from wiki_agentica.application.ports import SummaryHit, SummaryIndex

    idx = Fts5SearchIndex(Database(tmp_path / "index.sqlite", MIGRATIONS))
    assert isinstance(idx, SummaryIndex)
    idx.publish(_doc("DOC-000001", "El Quinto Sello", n=1), [_chunk("DOC-000001", 0, "texto")])

    def hit(group: str, level: str, text: str) -> SummaryHit:
        return SummaryHit(
            "DOC-000001",
            "El Quinto Sello",
            level,
            group,
            ("Sello",),
            text,
            ("DOC-000001@v1#c0000",),
            0.0,
        )

    idx.publish_summaries(
        "default",
        "DOC-000001",
        1,
        [
            hit(
                "doc",
                "document",
                "El Quinto Sello muestra que las almas bajo el altar son Israel [c0000].",
            ),
            hit("g001", "passage", "Saludos y anuncios del quinto sello [c0000]."),
        ],
    )
    found = idx.search_summaries(SearchQuery("default", "¿quiénes son las almas bajo el altar?"))
    assert found[0].group_id == "doc" and found[0].cited == ("DOC-000001@v1#c0000",)
    # "quinto sello" está en el título de todos: empate → se puntúa el texto (ADR-029)
    assert idx.search_summaries(SearchQuery("default", "¿qué es el quinto sello?"))[0].group_id in {
        "doc",
        "g001",
    }
    assert [h.group_id for h in idx.document_summaries("default", "DOC-000001")] == ["doc", "g001"]
    assert idx.search_summaries(SearchQuery("otro", "almas")) == []
    # republicar el documento borra sus resúmenes (eran de la versión anterior)
    idx.publish(
        _doc("DOC-000001", "El Quinto Sello", version=2, n=1),
        [_chunk("DOC-000001", 0, "x", version=2)],
    )
    assert idx.document_summaries("default", "DOC-000001") == []


def test_summaries_migration_from_v2(tmp_path: Path) -> None:
    path = tmp_path / "index.sqlite"
    Database(path, MIGRATIONS[:2]).close()
    idx = Fts5SearchIndex(Database(path, MIGRATIONS))
    assert idx.document_summaries("default", "DOC-000001") == []
