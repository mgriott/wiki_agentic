from __future__ import annotations

from wiki_agentica.domain.markdown import normalize_markdown
from wiki_agentica.domain.pages import PAGE_BREAK_MARKER, PageMap, split_page_markers

M = PAGE_BREAK_MARKER


def test_without_markers_returns_none() -> None:
    assert split_page_markers("# Hola\n") == ("# Hola\n", None)


def test_markers_are_removed_and_pages_located() -> None:
    md = f"# P1\n\nuno\n\n{M}\n\ndos\n\n{M}\n\n{M}\n\ncuatro\n"  # página 3 vacía
    clean, pm = split_page_markers(md)
    assert clean == "# P1\n\nuno\n\ndos\n\ncuatro\n"
    assert pm is not None
    assert pm.page_count == 4
    assert pm.page_at(clean.index("uno")) == 1
    assert pm.page_at(clean.index("dos")) == 2
    assert pm.page_at(clean.index("cuatro")) == 4  # la página vacía se salta
    assert pm.pages_for(clean.index("uno"), clean.index("dos") + 3) == (1, 2)
    assert normalize_markdown(clean).text == clean  # sigue normalizado


def test_marker_inline_with_text_and_at_edges() -> None:
    clean, pm = split_page_markers(f"{M}\nA\n{M}B\n{M}")
    assert clean == "A\n\nB\n"
    assert pm is not None
    assert pm.page_at(clean.index("B")) == 3


def test_empty_ranges() -> None:
    assert PageMap((0, 10)).pages_for(5, 5) == ()
    assert PageMap(()).pages_for(0, 3) == ()
