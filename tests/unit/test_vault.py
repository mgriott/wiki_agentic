"""Página Obsidian (F2-E3): el cuerpo canónico sobrevive intacto al envoltorio."""

from __future__ import annotations

from pathlib import Path

import pytest

from wiki_agentica.domain.vault import (
    HEADER_START,
    RELATED_START,
    RelatedLink,
    body_sha256,
    compose_page,
    relative_link,
    render_front_matter,
    render_header,
    render_related,
    split_page,
    system_properties,
)

TRICKY_BODIES = [
    "",
    "texto sin salto final",
    "## Título\n\nPárrafo.\n",
    "---\nempieza con una regla horizontal\n---\n",
    f"menciona {HEADER_START} dentro del texto\n",
    f"cita el marcador {RELATED_START} y sigue\n\n",
    "termina con varias líneas\n\n\n",
    "\n\nempieza con líneas en blanco\n",
]
CORPUS = Path(__file__).resolve().parents[2] / "data/workspaces/default/knowledge"
REAL_DOCS = sorted(CORPUS.glob("DOC-*.md")) or [
    pytest.param(None, marks=pytest.mark.skip("sin corpus local"))
]


@pytest.mark.parametrize("body", TRICKY_BODIES)
@pytest.mark.parametrize(
    "related", [None, "## Relacionados\n\n- [Otro](DOC-000002.md) — similitud léxica"]
)
def test_split_inverts_compose_exactly(body: str, related: str | None) -> None:
    page = compose_page('id: "DOC-000001"\ntags: ["a"]\n', "> Original: x", body, related)
    parts = split_page(page)
    assert parts.body == body
    assert parts.related == related
    assert parts.header == "> Original: x"
    assert parts.front_matter == 'id: "DOC-000001"\ntags: ["a"]\n'


@pytest.mark.parametrize("path", REAL_DOCS, ids=lambda p: getattr(p, "name", "skip"))
def test_real_corpus_bodies_round_trip(path: Path) -> None:
    body = split_page(
        path.read_text(encoding="utf-8")
    ).body  # ya migrada o no: el cuerpo es el mismo
    page = compose_page('id: "x"\n', "> h", body, "## Relacionados")
    assert body_sha256(split_page(page).body) == body_sha256(body)


def test_unwrapped_files_are_returned_untouched() -> None:
    for text in ("cuerpo canónico\n", "---\nno: es nuestro\n---\ncuerpo\n", "---\nsin cierre"):
        parts = split_page(text)
        assert parts.body == text and not parts.wrapped


def test_front_matter_puts_system_keys_first_and_keeps_user_keys() -> None:
    meta = {
        "id": "DOC-000001",
        "title": 'Rapture "1965"',
        "version": {"number": 2},
        "source": {"format": "pdf"},
        "publication": {"verification": "verified", "published_at": "2026-10-15T17:50:51"},
    }
    system = system_properties(meta, "../sources/DOC-000001/abc__Rapture.pdf")
    fm = render_front_matter(
        system, {"tags": ["sermón", "1965"], "id": "intento pisar", "notes": "x"}
    )
    lines = fm.splitlines()
    assert lines[0] == 'id: "DOC-000001"'
    assert 'title: "Rapture \\"1965\\""' in lines
    assert lines[-2:] == ['tags: ["sermón", "1965"]', 'notes: "x"']
    assert "intento pisar" not in fm  # una clave del sistema no se puede pisar


def test_header_related_and_relative_links() -> None:
    assert relative_link(
        "workspaces/default/knowledge", "workspaces/default/sources/D/a__x.pdf"
    ) == ("../sources/D/a__x.pdf")
    header = render_header("Rapture [v2].pdf", "../sources/x.pdf", 1, "unverified")
    assert header == "> Original: [Rapture \\[v2\\].pdf](../sources/x.pdf) · v1 · sin verificar"
    assert render_related([]) is None
    related = render_related([RelatedLink("DOC-000003", "El Quinto Sello", "lexical_similarity")])
    assert related == "## Relacionados\n\n- [El Quinto Sello](DOC-000003.md) — similitud léxica"


def test_link_targets_with_spaces_use_angle_brackets() -> None:
    from wiki_agentica.domain.vault import link_target

    assert (
        link_target("../sources/D/a__The Fifth Seal.pdf") == "<../sources/D/a__The Fifth Seal.pdf>"
    )
    assert link_target("../sources/D/a__Rapture.pdf") == "../sources/D/a__Rapture.pdf"
    header = render_header("The Fifth Seal.pdf", "../s/x y.pdf", 1, "verified")
    assert header == "> Original: [The Fifth Seal.pdf](<../s/x y.pdf>) · v1 · verificado"
