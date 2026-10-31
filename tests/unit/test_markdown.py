from __future__ import annotations

import pytest

from wiki_agentica.domain.markdown import (
    count_table_columns,
    detect_language,
    extract_title,
    find_headings,
    find_tables,
    markdown_stats,
    needs_review_from_conversion,
    normalize_markdown,
    structural_checks,
)

DOC = """# Informe anual 2024

Las ventas crecieron un 12% respecto de 2023.

## Resultados

| Región | Ventas |
|---|---|
| Norte | 1.250 |
| Sur | 980 |

<!-- image -->

```python
# esto no es un encabezado
| ni una tabla |
```
"""


def test_normalization_is_conservative_and_idempotent() -> None:
    raw = "\n\r\n# Título  \r\n\r\n\r\n\r\nCafé 1.250,50   \r\n\n\n"
    result = normalize_markdown(raw)
    assert result.text == "# Título\n\nCafé 1.250,50\n"
    assert result.operations == (
        "normalize_line_endings",
        "unicode_nfc",
        "strip_trailing_whitespace",
        "strip_leading_blank_lines",
        "collapse_blank_lines",
        "ensure_final_newline",
    )
    again = normalize_markdown(result.text)
    assert again.text == result.text
    assert again.operations == ()


def test_normalization_never_changes_words_or_numbers() -> None:
    raw = "Total: 1.234.567,89 USD — señal «ok» ﬁnal\n"
    assert normalize_markdown(raw).text == raw  # ni siquiera expande ligaduras (NFC, no NFKC)


def test_empty_markdown_stays_empty() -> None:
    assert normalize_markdown("  \n\n").text == ""


def test_headings_ignore_code_blocks_and_strip_inline_markup() -> None:
    headings = find_headings(DOC + "\n### **Anexo** [A](x.md) ##\n")
    assert [(h.level, h.text) for h in headings] == [
        (1, "Informe anual 2024"),
        (2, "Resultados"),
        (3, "Anexo A"),
    ]


def test_tables_are_detected_outside_code() -> None:
    tables = find_tables(DOC)
    assert len(tables) == 1
    assert tables[0].column_counts == (2, 2, 2, 2)
    assert tables[0].consistent
    assert count_table_columns(r"| a \| b | c |") == 2


def test_title_prefers_level1_and_ignores_late_headings() -> None:
    body = "texto\n" * 50
    assert extract_title(f"## Intro\n{body}# Principal\n", "x.pdf") == "Principal"
    assert extract_title(f"## Cerca del inicio\n{body}", "x.pdf") == "Cerca del inicio"
    # Caso Rapture: el primer encabezado aparece al 65 % del documento
    assert extract_title(f"{body}{body}## Tardío\n{body}", "Rapture.pdf") == "Rapture"


def test_spanish_word_todo_is_not_a_marker() -> None:
    report = structural_checks("# T\n\nEstá todo bien, Todo listo.\n")
    assert report.warnings == ()
    flagged = structural_checks("# T\n\nTODO: revisar. Output Truncated here.\n")
    assert flagged.warnings == ("suspicious_markers: todo, truncated",)


def test_title_falls_back_to_filename() -> None:
    assert extract_title(DOC, "x.pdf") == "Informe anual 2024"
    assert extract_title("solo texto", "dir/mi_informe-final.v2.pdf") == "mi informe final.v2"
    assert extract_title("", ".pdf") == "Sin título"


@pytest.mark.parametrize(
    ("text", "code"),
    [
        (
            "El informe de la empresa muestra que las ventas de este año fueron muy buenas " * 3,
            "es",
        ),
        ("The report of the company shows that the sales for this year were good and " * 3, "en"),
        ("1234 5678 xyzzy " * 10, "und"),
        ("muy corto", "und"),
    ],
)
def test_language_heuristic(text: str, code: str) -> None:
    guess = detect_language(text)
    assert guess.code == code
    assert guess.method == "heuristic"


def test_stats() -> None:
    stats = markdown_stats(DOC)
    assert stats["headings"] == 2
    assert stats["tables"] == 1
    assert stats["images"] == 1
    assert stats["replacement_chars"] == 0
    assert stats["lines"] == DOC.count("\n")


def test_structural_pass() -> None:
    report = structural_checks(DOC)
    assert report.passed
    assert report.warnings == ()


def test_structural_empty_is_mandatory_error() -> None:
    report = structural_checks("<!-- image -->\n\n<!-- image -->\n")
    assert not report.passed
    assert report.errors[0].startswith("markdown_empty")


def test_structural_warnings() -> None:
    long_text = "palabra " * 301
    md = f"{long_text}\nTODO revisar ��\n\n| a | b |\n|---|---|\n| 1 | 2 | 3 |\n"
    report = structural_checks(md, docling_status="partial_success", docling_errors=["p3"])
    assert report.passed  # solo advertencias
    kinds = {w.split(":")[0] for w in report.warnings}
    assert kinds == {
        "replacement_chars",
        "suspicious_markers",
        "no_headings",
        "table_columns",
        "docling_status",
        "docling_errors",
    }


def test_conversion_review_rule() -> None:
    assert needs_review_from_conversion("partial_success", [])
    assert needs_review_from_conversion("success", ["algo"])
    assert not needs_review_from_conversion("success", [])
