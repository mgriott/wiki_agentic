"""Markdown canónico: normalización conservadora, título, idioma y controles estructurales.

La normalización **nunca** altera palabras ni cifras (§11.3 ``normalize``): solo fines de línea,
composición Unicode canónica (NFC), espacios finales y líneas en blanco.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from wiki_agentica.domain.models import StructuralReport
from wiki_agentica.domain.text import IMAGE_PLACEHOLDER, collapse_whitespace, fold, words

_FENCE_RE = re.compile(r"^\s{0,3}(```|~~~)")
_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_TRAILING_WS_RE = re.compile(r"[ \t]+$", re.M)
_BLANK_RUN_RE = re.compile(r"\n{3,}")
# TODO/FIXME solo en mayúsculas: en español "todo" es una palabra común (caso Rapture).
_MARKERS_RE = re.compile(r"\b(TODO|FIXME|(?i:truncated|extraction failed))\b")
_INLINE_MD_RE = re.compile(r"[*_`]+|\[([^\]]*)\]\([^)]*\)")

REPLACEMENT_CHAR = "�"
MIN_WORDS_EXPECTING_HEADINGS = 300


# ------------------------------------------------------------------ normalización


@dataclass(frozen=True, slots=True)
class NormalizedMarkdown:
    text: str
    operations: tuple[str, ...]


def normalize_markdown(text: str) -> NormalizedMarkdown:
    """Normalización conservadora e idempotente; registra solo las operaciones con efecto."""
    ops: list[str] = []

    def apply(name: str, value: str, new: str) -> str:
        if new != value:
            ops.append(name)
        return new

    out = apply("normalize_line_endings", text, text.replace("\r\n", "\n").replace("\r", "\n"))
    out = apply("unicode_nfc", out, unicodedata.normalize("NFC", out))
    out = apply("strip_trailing_whitespace", out, _TRAILING_WS_RE.sub("", out))
    out = apply("strip_leading_blank_lines", out, out.lstrip("\n"))
    out = apply("collapse_blank_lines", out, _BLANK_RUN_RE.sub("\n\n", out))
    final = out.rstrip("\n") + "\n" if out.strip() else ""
    out = apply("ensure_final_newline", out, final)
    return NormalizedMarkdown(out, tuple(ops))


# ------------------------------------------------------------------ recorrido de líneas


@dataclass(frozen=True, slots=True)
class Heading:
    level: int
    text: str
    line_no: int  # 0-based


def iter_content_lines(markdown: str) -> Iterator[tuple[int, str, bool]]:
    """``(n.º de línea, línea, dentro_de_bloque_de_código)``."""
    in_code = False
    for line_no, line in enumerate(markdown.split("\n")):
        if _FENCE_RE.match(line):
            yield line_no, line, True
            in_code = not in_code
            continue
        yield line_no, line, in_code


def find_headings(markdown: str) -> list[Heading]:
    headings: list[Heading] = []
    for line_no, line, in_code in iter_content_lines(markdown):
        if in_code:
            continue
        match = _HEADING_RE.match(line)
        if match:
            headings.append(Heading(len(match.group(1)), clean_inline(match.group(2)), line_no))
    return headings


def clean_inline(text: str) -> str:
    """Quita énfasis y enlaces Markdown de un texto corto (títulos)."""
    return collapse_whitespace(_INLINE_MD_RE.sub(lambda m: m.group(1) or "", text))


@dataclass(frozen=True, slots=True)
class TableBlock:
    start_line: int
    rows: tuple[str, ...]

    @property
    def column_counts(self) -> tuple[int, ...]:
        return tuple(count_table_columns(row) for row in self.rows)

    @property
    def consistent(self) -> bool:
        return len(set(self.column_counts)) <= 1


def count_table_columns(row: str) -> int:
    body = row.strip()
    body = body.removeprefix("|").removesuffix("|")
    return len(re.split(r"(?<!\\)\|", body))


def find_tables(markdown: str) -> list[TableBlock]:
    tables: list[TableBlock] = []
    current: list[str] = []
    start = 0
    for line_no, line, in_code in iter_content_lines(markdown):
        is_row = not in_code and line.lstrip().startswith("|")
        if is_row:
            if not current:
                start = line_no
            current.append(line)
        elif current:
            tables.append(TableBlock(start, tuple(current)))
            current = []
    if current:
        tables.append(TableBlock(start, tuple(current)))
    return tables


# ------------------------------------------------------------------ título e idioma


TITLE_HEADING_MAX_POSITION = 0.2


def clean_title(title: str) -> str:
    """Quita repeticiones: un PDF puede traer el título en varias líneas («EL FUTURO HOGAR… El
    Futuro Hogar… EL FUTURO HOGAR…») y Docling las une en un solo encabezado. Si el texto es la
    misma frase repetida (sin importar mayúsculas), queda una copia, de preferencia la que no está
    toda en mayúsculas. Un título normal no cambia."""
    words = collapse_whitespace(title).split(" ")
    folded = [re.sub(r"\W+", "", w).casefold() for w in words]
    for size in range(1, len(words) // 2 + 1):
        if len(words) % size or folded != folded[:size] * (len(words) // size):
            continue
        copies = [" ".join(words[i : i + size]) for i in range(0, len(words), size)]
        return next((c for c in copies if not c.isupper()), copies[0])
    return " ".join(words)


def extract_title(markdown: str, original_name: str) -> str:
    """Título del documento.

    1. Primer encabezado de nivel 1.
    2. Si no hay, el primer encabezado solo si aparece en el primer 20 % del documento: Docling no
       siempre detecta la jerarquía de un PDF y el primer encabezado puede estar a mitad de texto.
    3. Si no, el nombre del archivo sin extensión.
    """
    headings = [h for h in find_headings(markdown) if h.text]
    level1 = next((h for h in headings if h.level == 1), None)
    if level1 is not None:
        return clean_title(level1.text)
    total_lines = max(markdown.count("\n"), 1)
    if headings and headings[0].line_no / total_lines <= TITLE_HEADING_MAX_POSITION:
        return clean_title(headings[0].text)
    stem = original_name.rsplit("/", 1)[-1]
    stem = stem.rsplit(".", 1)[0] if "." in stem else stem
    return collapse_whitespace(re.sub(r"[_\-]+", " ", stem)) or "Sin título"


_STOPWORDS: dict[str, frozenset[str]] = {
    "es": frozenset(
        "de la que el en y a los se del las un por con no una su para es al lo como mas o pero "
        "sus le ha me si sin sobre este ya entre cuando todo esta ser son dos tambien fue habia "
        "muy hasta desde donde".split()
    ),
    "en": frozenset(
        "the of and to in is that for it as was with be by on not he this are or his from at "
        "which but have an they you were her she there been has their one all would will can "
        "if more when what".split()
    ),
}


@dataclass(frozen=True, slots=True)
class LanguageGuess:
    code: str  # "es" | "en" | "und"
    score: float  # proporción de palabras que son stopwords del idioma elegido
    method: str = "heuristic"  # nunca afirmar más certeza de la que hay (§14)


def detect_language(text: str, *, min_words: int = 20, min_score: float = 0.05) -> LanguageGuess:
    tokens = words(fold(text))
    if len(tokens) < min_words:
        return LanguageGuess("und", 0.0)
    scores = {
        lang: sum(token in stop for token in tokens) / len(tokens)
        for lang, stop in _STOPWORDS.items()
    }
    best = max(scores, key=lambda lang: scores[lang])
    if scores[best] < min_score:
        return LanguageGuess("und", round(scores[best], 4))
    return LanguageGuess(best, round(scores[best], 4))


# ------------------------------------------------------------------ controles estructurales (§13.1)


def markdown_stats(markdown: str) -> dict[str, int]:
    text_wo_images = markdown.replace(IMAGE_PLACEHOLDER, "")
    return {
        "lines": markdown.count("\n") + (0 if markdown.endswith("\n") or not markdown else 1),
        "words": len(words(text_wo_images)),
        "chars": len(markdown),
        "headings": len(find_headings(markdown)),
        "tables": len(find_tables(markdown)),
        "images": markdown.count(IMAGE_PLACEHOLDER) + len(re.findall(r"!\[[^\]]*\]\(", markdown)),
        "replacement_chars": markdown.count(REPLACEMENT_CHAR),
    }


def structural_checks(
    markdown: str,
    *,
    docling_status: str = "success",
    docling_errors: Sequence[str] = (),
) -> StructuralReport:
    """Automatiza ``validate_markdown.sh``. Errores = obligatorios; advertencias = informativas.

    Los controles de archivos, hashes y esquema de metadatos (también obligatorios) se hacen en
    la capa de aplicación porque requieren I/O.
    """
    stats = markdown_stats(markdown)
    errors: list[str] = []
    warnings: list[str] = []

    if not markdown.replace(IMAGE_PLACEHOLDER, "").strip():
        errors.append("markdown_empty: el Markdown está vacío (descontando marcadores de imagen)")

    if stats["replacement_chars"]:
        warnings.append(f"replacement_chars: {stats['replacement_chars']} caracteres '�'")

    markers = sorted({m.group(1).lower() for m in _MARKERS_RE.finditer(markdown)})
    if markers:
        warnings.append(f"suspicious_markers: {', '.join(markers)}")

    if stats["headings"] == 0 and stats["words"] > MIN_WORDS_EXPECTING_HEADINGS:
        warnings.append(
            f"no_headings: {stats['words']} palabras sin encabezados (segmentación pobre)"
        )

    for table in find_tables(markdown):
        if not table.consistent:
            warnings.append(
                f"table_columns: tabla en línea {table.start_line + 1} con columnas "
                f"inconsistentes {sorted(set(table.column_counts))}"
            )

    if docling_status != "success":
        warnings.append(f"docling_status: {docling_status}")
    if docling_errors:
        warnings.append(f"docling_errors: {len(docling_errors)} errores reportados por Docling")

    return StructuralReport(stats=stats, errors=tuple(errors), warnings=tuple(warnings))


def needs_review_from_conversion(docling_status: str, docling_errors: Sequence[str]) -> bool:
    """``partial_success`` o errores de Docling ⇒ revisión (§13.1)."""
    return docling_status == "partial_success" or bool(docling_errors)
