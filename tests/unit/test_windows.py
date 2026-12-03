"""Ventanas de texto para la búsqueda semántica (ADR-031)."""

from __future__ import annotations

from wiki_agentica.domain.windows import split_windows

TEXT = " ".join(f"Esta es la oración número {n} del texto de prueba." for n in range(40))


def test_short_or_disabled_returns_the_whole_text() -> None:
    assert split_windows("Hola   mundo.", 600) == ["Hola mundo."]
    assert split_windows(TEXT, 0) == [" ".join(TEXT.split())]
    assert split_windows("   ", 600) == []


def test_windows_reach_the_size_and_cover_the_text() -> None:
    windows = split_windows(TEXT, 300)
    assert len(windows) > 3
    assert all(len(w) >= 300 for w in windows[:-1])
    assert all(f"número {n} " in " ".join(windows) for n in range(40))


def test_consecutive_windows_share_one_sentence() -> None:
    first, second = split_windows(TEXT, 300)[:2]
    last_sentence = first.rsplit(". ", 1)[-1].rstrip(".")
    assert last_sentence in second
    assert split_windows(TEXT, 300, overlap_sentences=0)[1] != second


def test_is_deterministic_and_never_drops_the_tail() -> None:
    assert split_windows(TEXT, 300) == split_windows(TEXT, 300)
    text = "Una oración que llena casi toda la ventana de prueba. " * 6 + "Fin."
    windows = split_windows(text, 300)
    assert len(windows) == 1 and windows[0].endswith("Fin.")  # la cola corta se une, no se pierde
    long_tail = "Una oración que llena casi toda la ventana de prueba. " * 6 + "Final. " * 30
    assert split_windows(long_tail, 300)[-1].endswith("Final.")
