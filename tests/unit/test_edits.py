from __future__ import annotations

from wiki_agentica.domain.edits import remap_offsets, unified_diff

OLD = "uno\ndos\ntres\n" + "cuatro\ncinco\n" + "seis\n"
#      p1: 0                p2: 13            p3: 25
STARTS = [0, OLD.index("cuatro"), OLD.index("seis")]


def test_unchanged_text_maps_identically() -> None:
    assert remap_offsets(OLD, OLD, STARTS) == STARTS


def test_insertion_before_a_page_shifts_it() -> None:
    new = OLD.replace("dos\n", "dos\ndos y medio, agregado\n")
    mapped = remap_offsets(OLD, new, STARTS)
    assert [new[m : m + 6] for m in mapped] == ["uno\ndo", "cuatro", "seis\n"]


def test_edit_inside_a_page_keeps_later_pages_exact() -> None:
    new = OLD.replace("cinco", "CINCO corregido")
    mapped = remap_offsets(OLD, new, STARTS)
    assert new[mapped[1] :].startswith("cuatro") and new[mapped[2] :].startswith("seis")


def test_deleting_a_whole_page_collapses_it_without_going_backwards() -> None:
    new = OLD.replace("cuatro\ncinco\n", "")
    mapped = remap_offsets(OLD, new, STARTS)
    assert mapped == sorted(mapped)
    assert new[mapped[2] :].startswith("seis")
    assert mapped[1] == mapped[2]  # página vacía: PageMap la salta


def test_offset_at_end_and_empty_texts() -> None:
    assert remap_offsets(OLD, OLD + "más\n", [len(OLD)]) == [len(OLD) + 4]
    assert remap_offsets("", "nuevo\n", [0]) == [0]


def test_unified_diff_names_both_sides_and_is_bounded() -> None:
    diff = unified_diff(OLD, OLD.replace("dos", "DOS"), "DOC-000001.md")
    assert "--- DOC-000001.md (publicado)" in diff and "-dos" in diff and "+DOS" in diff
    huge = unified_diff("a\n" * 5000, "b\n" * 5000, "x")
    assert huge.endswith("líneas más]\n")
