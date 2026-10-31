"""Segmentación ``markdown-headings-v1`` con procedencia (§16). Pura y determinista.

* Cada encabezado (fuera de bloques de código) abre una sección con ``heading_path`` y un
  ``section_id`` estable (``s0001``…) numerado en orden, incluidas las secciones vacías.
* Bloques: párrafos, tablas completas, bloques de código completos y la línea de encabezado.
* Se empaquetan bloques hasta ``max_chars``. Párrafo mayor → por oraciones (y, si hace falta, por
  palabras). Tabla mayor → por filas, **repitiendo el encabezado** de la tabla.
* ``content`` es el texto exacto del Markdown canónico entre ``char_start`` y ``char_end``, salvo
  en trozos de tabla, donde se antepone el encabezado repetido.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from wiki_agentica.domain.identifiers import format_section_id
from wiki_agentica.domain.markdown import clean_inline, iter_content_lines
from wiki_agentica.domain.models import Chunk
from wiki_agentica.domain.provenance import ProvenanceIndex
from wiki_agentica.domain.text import IMAGE_PLACEHOLDER

STRATEGY = "markdown-headings-v1"
_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_SENTENCE_END_RE = re.compile(r"(?<=[.!?…:;])\s+")


@dataclass(frozen=True, slots=True)
class _Block:
    start: int
    end: int
    kind: str  # heading | paragraph | table | code


@dataclass(frozen=True, slots=True)
class _Section:
    section_id: str
    heading_path: tuple[str, ...]
    blocks: tuple[_Block, ...]


@dataclass(frozen=True, slots=True)
class _Piece:
    start: int
    end: int
    prefix: str = ""  # encabezado repetido en trozos de tabla
    heading: bool = False


def _line_offsets(markdown: str) -> list[int]:
    offsets, pos = [], 0
    for line in markdown.split("\n"):
        offsets.append(pos)
        pos += len(line) + 1
    return offsets


def _sections(markdown: str) -> list[_Section]:
    offsets = _line_offsets(markdown)
    lines = markdown.split("\n")
    sections: list[_Section] = []
    stack: list[tuple[int, str]] = []
    current_path: tuple[str, ...] = ()
    blocks: list[_Block] = []
    block_start: int | None = None
    block_kind = "paragraph"
    in_code = False

    def line_end(i: int) -> int:
        return offsets[i] + len(lines[i])

    def close_block(last_line: int) -> None:
        nonlocal block_start
        if block_start is not None:
            blocks.append(_Block(offsets[block_start], line_end(last_line), block_kind))
            block_start = None

    def close_section() -> None:
        nonlocal blocks
        if blocks or sections or current_path:
            sections.append(
                _Section(format_section_id(len(sections) + 1), current_path, tuple(blocks))
            )
        blocks = []

    prev = -1
    for i, line, is_code in iter_content_lines(markdown):
        fence = is_code and not in_code and line.lstrip().startswith(("```", "~~~"))
        if in_code or fence:
            if not in_code:
                close_block(prev)
                block_start, block_kind = i, "code"
                in_code = True
            elif line.lstrip().startswith(("```", "~~~")):
                in_code = False
                close_block(i)
            prev = i
            continue
        heading = _HEADING_RE.match(line)
        if heading:
            close_block(prev)
            close_section()
            level = len(heading.group(1))
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, clean_inline(heading.group(2))))
            current_path = tuple(text for _, text in stack)
            blocks.append(_Block(offsets[i], line_end(i), "heading"))
        elif not line.strip():
            close_block(prev)
        else:
            is_row = line.lstrip().startswith("|")
            kind = "table" if is_row else "paragraph"
            if block_start is not None and kind != block_kind:
                close_block(prev)
            if block_start is None:
                block_start, block_kind = i, kind
        prev = i
    close_block(prev)
    if in_code:
        in_code = False
    close_section()
    return sections


def _split_paragraph(markdown: str, block: _Block, max_chars: int) -> list[_Piece]:
    text = markdown[block.start : block.end]
    cuts = [0] + [m.end() for m in _SENTENCE_END_RE.finditer(text)] + [len(text)]
    units = [(cuts[k], cuts[k + 1]) for k in range(len(cuts) - 1) if cuts[k] < cuts[k + 1]]
    refined: list[tuple[int, int]] = []
    for a, b in units:  # oraciones gigantes: cortar por espacios
        while b - a > max_chars:
            cut = text.rfind(" ", a, a + max_chars)
            cut = cut + 1 if cut > a else a + max_chars
            refined.append((a, cut))
            a = cut
        refined.append((a, b))
    pieces: list[_Piece] = []
    start, end = refined[0]
    for a, b in refined[1:]:
        if b - start > max_chars:
            pieces.append(_Piece(block.start + start, block.start + end))
            start = a
        end = b
    pieces.append(_Piece(block.start + start, block.start + end))
    return pieces


def _split_table(markdown: str, block: _Block, max_chars: int) -> list[_Piece]:
    text = markdown[block.start : block.end]
    rows = text.split("\n")
    header_rows = 2 if len(rows) > 1 and set(rows[1].replace("|", "").strip()) <= set("-: ") else 1
    header = "\n".join(rows[:header_rows]) + "\n"
    pieces: list[_Piece] = []
    pos = len(header)
    first = True
    chunk_start = 0
    size = len(header)
    for row in rows[header_rows:]:
        row_len = len(row) + 1
        if size + row_len > max_chars and size > len(header):
            pieces.append(_make_table_piece(block, header, first, chunk_start, pos - 1))
            first = False
            chunk_start = pos
            size = len(header)
        size += row_len
        pos += row_len
    pieces.append(_make_table_piece(block, header, first, chunk_start, min(pos, len(text))))
    return pieces


def _make_table_piece(block: _Block, header: str, first: bool, start: int, end: int) -> _Piece:
    end = min(block.start + end, block.end)
    if first:
        return _Piece(block.start, end)
    return _Piece(block.start + start, end, prefix=header)


def _pieces(markdown: str, block: _Block, max_chars: int) -> list[_Piece]:
    if block.kind == "heading":
        return [_Piece(block.start, block.end, heading=True)]
    if block.end - block.start <= max_chars:
        return [_Piece(block.start, block.end)]
    if block.kind == "table":
        return _split_table(markdown, block, max_chars)
    if block.kind == "paragraph":
        return _split_paragraph(markdown, block, max_chars)
    return [_Piece(block.start, block.end)]  # código/encabezado: nunca se cortan


def _group_pieces(markdown: str, section: _Section, max_chars: int) -> list[list[_Piece]]:
    """Agrupa los trozos de una sección en fragmentos de hasta ``max_chars``."""
    groups: list[list[_Piece]] = []
    group: list[_Piece] = []
    for block in section.blocks:
        for piece in _pieces(markdown, block, max_chars):
            only_headings = all(p.heading for p in group)
            too_big = bool(group) and piece.end - group[0].start > max_chars
            # Un encabezado nunca queda solo: viaja con el primer trozo de su contenido.
            if group and (piece.prefix or too_big) and not only_headings:
                groups.append(group)
                group = []
            group.append(piece)
            if piece.prefix:  # trozo de tabla con encabezado repetido: fragmento propio
                groups.append(group)
                group = []
    if group:
        groups.append(group)
    return groups


def _has_content(markdown: str, section: _Section) -> bool:
    return any(
        markdown[b.start : b.end].replace(IMAGE_PLACEHOLDER, "").strip()
        for b in section.blocks
        if b.kind != "heading"
    )


def chunk_markdown(
    markdown: str,
    *,
    doc_id: str,
    version: int,
    source_sha256: str,
    provenance: ProvenanceIndex,
    max_chars: int = 1800,
) -> list[Chunk]:
    chunks: list[Chunk] = []
    for section in _sections(markdown):
        if not _has_content(markdown, section):
            continue  # sección vacía: no genera fragmento, su título queda en heading_path
        for group in _group_pieces(markdown, section, max_chars):
            start, end = group[0].start, group[-1].end
            content = group[0].prefix + markdown[start:end]
            chunks.append(
                Chunk(
                    doc_id=doc_id,
                    version=version,
                    ordinal=len(chunks),
                    section_id=section.section_id,
                    heading_path=section.heading_path,
                    content=content,
                    char_start=start,
                    char_end=end,
                    locator=provenance.locate(content, start, end),
                    source_sha256=source_sha256,
                    strategy=STRATEGY,
                )
            )
    return chunks
