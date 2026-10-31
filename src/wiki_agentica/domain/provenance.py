"""Procedencia de fragmentos a partir del DoclingDocument JSON (§12). Puro: recibe ``dict``.

Estrategia por formato (ADR-017, verificada con salidas reales de docling-serve 1.37.0):

* **PDF / imágenes**: páginas por desplazamiento con el ``PageMap`` de marcadores; si no hay mapa,
  emparejamiento de prefijos contra ``texts[].prov[].page_no``.
* **XLSX**: hojas. Cada tabla/texto cuelga de un grupo ``label == "sheet"`` cuyo ``name`` es el
  nombre de la hoja. (Los marcadores de página salen corridos en XLSX: no se usan.)
* **PPTX**: diapositivas = ``prov[].page_no``. (Ídem marcadores.) Las notas del orador vienen con
  ``content_layer == "notes"`` y no están en el Markdown: se ignoran.
* **DOCX / HTML / MD / CSV**: sin páginas fijas → localizador de sección.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from wiki_agentica.domain.models import Locator
from wiki_agentica.domain.pages import PageMap
from wiki_agentica.domain.states import LocatorKind, SourceFormat
from wiki_agentica.domain.text import collapse_whitespace, fold

PAGINATED = frozenset(
    {
        SourceFormat.PDF,
        SourceFormat.PNG,
        SourceFormat.JPEG,
        SourceFormat.TIFF,
        SourceFormat.BMP,
        SourceFormat.WEBP,
    }
)
_MD_SYNTAX_RE = re.compile(r"(^|\s)(#{1,6}|[-*+]|>|\d+\.)\s|[|*_`]|-{3,}|:?-{3,}:?")
MIN_ELEMENT_CHARS = 12
PREFIX_CHARS = 32


def plain(text: str) -> str:
    """Texto comparable: sin sintaxis Markdown, plegado y con espacios colapsados."""
    return collapse_whitespace(fold(_MD_SYNTAX_RE.sub(" ", text)))


@dataclass(frozen=True, slots=True)
class _Anchor:
    needle: str
    unit: str  # número de página/diapositiva o nombre de hoja


@dataclass(frozen=True, slots=True)
class ProvenanceIndex:
    source_format: SourceFormat
    kind: LocatorKind
    anchors: tuple[_Anchor, ...]
    page_map: PageMap | None = None

    @property
    def uses_page_map(self) -> bool:
        return self.page_map is not None and self.source_format in PAGINATED

    def locate(self, content: str, char_start: int, char_end: int) -> Locator:
        if self.uses_page_map and self.page_map is not None:
            pages = self.page_map.pages_for(char_start, char_end)
            if pages:
                return Locator(LocatorKind.PAGES, pages=pages)
        if self.kind is LocatorKind.SECTION or not self.anchors:
            return Locator(LocatorKind.SECTION)
        haystack = plain(content)
        units: list[str] = []
        for anchor in self.anchors:
            if anchor.needle in haystack and anchor.unit not in units:
                units.append(anchor.unit)
        if not units:
            return Locator(LocatorKind.SECTION)
        match self.kind:
            case LocatorKind.SHEETS:
                return Locator(LocatorKind.SHEETS, sheets=tuple(units))
            case LocatorKind.SLIDES:
                return Locator(LocatorKind.SLIDES, slides=tuple(sorted({int(u) for u in units})))
            case _:
                return Locator(LocatorKind.PAGES, pages=tuple(sorted({int(u) for u in units})))


def build_provenance(
    docling_json: Mapping[str, Any] | None,
    source_format: SourceFormat,
    page_map: PageMap | None = None,
) -> ProvenanceIndex:
    if source_format is SourceFormat.XLSX:
        kind = LocatorKind.SHEETS
    elif source_format is SourceFormat.PPTX:
        kind = LocatorKind.SLIDES
    elif source_format in PAGINATED:
        kind = LocatorKind.PAGES
    else:
        kind = LocatorKind.SECTION
    if docling_json is None or kind is LocatorKind.SECTION:
        return ProvenanceIndex(source_format, kind, (), page_map)

    sheet_of_group = _sheet_groups(docling_json) if kind is LocatorKind.SHEETS else {}
    anchors: list[_Anchor] = []
    for item in docling_json.get("texts", []):
        if item.get("content_layer", "body") != "body":
            continue
        unit = _unit(item, kind, sheet_of_group)
        needle = plain(str(item.get("text", "")))[:PREFIX_CHARS]
        if unit is not None and len(needle) >= MIN_ELEMENT_CHARS:
            anchors.append(_Anchor(needle, unit))
    for table in docling_json.get("tables", []):
        if table.get("content_layer", "body") != "body":
            continue
        unit = _unit(table, kind, sheet_of_group)
        needle = _table_needle(table)
        if unit is not None and len(needle) >= MIN_ELEMENT_CHARS:
            anchors.append(_Anchor(needle, unit))
    return ProvenanceIndex(source_format, kind, tuple(anchors), page_map)


def _sheet_groups(docling_json: Mapping[str, Any]) -> dict[str, str]:
    return {
        f"#/groups/{i}": str(group.get("name", f"hoja{i + 1}"))
        for i, group in enumerate(docling_json.get("groups", []))
        if group.get("label") == "sheet"
    }


def _unit(item: Mapping[str, Any], kind: LocatorKind, sheets: Mapping[str, str]) -> str | None:
    if kind is LocatorKind.SHEETS:
        parent = (item.get("parent") or {}).get("$ref", "")
        return sheets.get(parent)
    prov = item.get("prov") or []
    if not prov:
        return None
    return str(prov[0].get("page_no"))


def _table_needle(table: Mapping[str, Any]) -> str:
    cells = (table.get("data") or {}).get("table_cells") or []
    # Solo la fila de encabezado: el chunking repite el encabezado en cada trozo de tabla (§16).
    first_rows = sorted(
        (c for c in cells if c.get("start_row_offset_idx", 0) == 0),
        key=lambda c: (c.get("start_row_offset_idx", 0), c.get("start_col_offset_idx", 0)),
    )
    return plain(" ".join(str(c.get("text", "")) for c in first_rows))[:PREFIX_CHARS]
