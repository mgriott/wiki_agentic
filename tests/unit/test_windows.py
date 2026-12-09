"""Ventanas de texto para la búsqueda semántica (ADR-031)."""

from __future__ import annotations

from wiki_agentica.domain.windows import (
    focus_window,
    split_windows,
    window_context,
    with_context,
)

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


def test_focus_window_picks_the_window_that_matches_the_question() -> None:
    text = TEXT + " La trompeta llama a la fiesta de las bodas del Cordero. " + TEXT
    window = focus_window(text, ["trompet", "fiesta"], 300)
    assert "trompeta llama a la fiesta" in window
    assert len(window) < len(text) / 2


def test_focus_window_ignores_accents_and_ties_go_to_the_first_window() -> None:
    assert "oración número 0 " in focus_window(TEXT, ["zzzz"], 300)
    text = TEXT + " El águila reconoció su voz. " + TEXT
    assert "águila" in focus_window(text, ["aguila"], 300)


def test_focus_window_leaves_short_text_and_no_terms_alone() -> None:
    assert focus_window("Texto  corto.", ["texto"], 600) == "Texto  corto."
    assert focus_window(TEXT, [], 0) == TEXT
    assert focus_window(TEXT, [], 300) == split_windows(TEXT, 300)[0]


def test_window_context_joins_title_and_headings_without_repeating_the_title() -> None:
    assert window_context("Informe anual", ("Informe anual", "Resultados", "Ventas")) == (
        "Informe anual > Resultados > Ventas"
    )
    # un PDF con el título repetido en mayúsculas y minúsculas queda con una sola copia
    assert window_context("EL SELLO El Sello", ("El sello",)) == "El Sello"
    assert window_context("", ()) == ""
    assert len(window_context("T" * 500, ("a",))) <= 200


def test_with_context_prepends_only_when_there_is_context() -> None:
    assert with_context("Texto.", "Doc > Sección") == "Doc > Sección\nTexto."
    assert with_context("Texto.", "") == "Texto."
