"""Extractores de referencia independientes de Docling (§12). Solo biblioteca estándar + poppler.

Su salida se usa únicamente para medir cobertura (fidelidad), nunca como contenido publicado.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import zipfile
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

from wiki_agentica.domain.models import ReferenceText, ReferenceUnit
from wiki_agentica.domain.states import LocatorKind, SourceFormat

MAX_XML_MEMBER_BYTES = 200 * 1024 * 1024  # protección contra bombas zip

_NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}


class ReferenceExtractionError(Exception):
    pass


def _read_member(archive: zipfile.ZipFile, name: str) -> bytes:
    info = archive.getinfo(name)
    if info.file_size > MAX_XML_MEMBER_BYTES:
        raise ReferenceExtractionError(f"{name}: {info.file_size} bytes descomprimidos (límite)")
    return archive.read(name)


def _xml(archive: zipfile.ZipFile, name: str) -> ET.Element:
    return ET.fromstring(_read_member(archive, name))


# ------------------------------------------------------------------ PDF


class PdfTextExtractor:
    """``pdftotext`` por página (separadas por ``\\f``) en orden de lectura."""

    def __init__(self, timeout_s: float = 120.0) -> None:
        self.timeout_s = timeout_s

    def available(self) -> bool:
        return shutil.which("pdftotext") is not None

    def extract(self, path: Path) -> ReferenceText | None:
        if not self.available():
            return None
        proc = subprocess.run(
            ["pdftotext", "-enc", "UTF-8", str(path), "-"],
            capture_output=True,
            timeout=self.timeout_s,
            check=False,
        )
        if proc.returncode != 0:
            raise ReferenceExtractionError(proc.stderr.decode(errors="replace").strip())
        pages = proc.stdout.decode("utf-8", errors="replace").split("\f")
        if pages and not pages[-1].strip():
            pages.pop()
        units = tuple(
            ReferenceUnit(f"p{i}", LocatorKind.PAGES, text) for i, text in enumerate(pages, 1)
        )
        return ReferenceText("pdftotext", units, note=f"{len(units)} páginas")


# ------------------------------------------------------------------ OOXML


def extract_docx(path: Path) -> ReferenceText:
    """Párrafos de ``word/document.xml`` (sin encabezados/pies: Word no tiene páginas fijas)."""
    with zipfile.ZipFile(path) as archive:
        root = _xml(archive, "word/document.xml")
    paragraphs = []
    for para in root.iter(f"{{{_NS['w']}}}p"):
        text = "".join(node.text or "" for node in para.iter(f"{{{_NS['w']}}}t"))
        if text.strip():
            paragraphs.append(text)
    unit = ReferenceUnit("document", LocatorKind.SECTION, "\n".join(paragraphs))
    return ReferenceText("ooxml-xml", (unit,))


def _slide_number(name: str) -> int:
    match = re.search(r"slide(\d+)\.xml$", name)
    return int(match.group(1)) if match else 0


def extract_pptx(path: Path) -> ReferenceText:
    """Texto ``a:t`` de cada ``ppt/slides/slideN.xml`` en orden numérico (sin notas del orador)."""
    with zipfile.ZipFile(path) as archive:
        names = sorted(
            (n for n in archive.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
            key=_slide_number,
        )
        units = []
        for name in names:
            root = _xml(archive, name)
            text = "\n".join(t.text or "" for t in root.iter(f"{{{_NS['a']}}}t"))
            units.append(ReferenceUnit(f"slide{_slide_number(name)}", LocatorKind.SLIDES, text))
    return ReferenceText("ooxml-xml", tuple(units))


def extract_xlsx(path: Path) -> ReferenceText:
    """Textos de cada hoja: *shared strings*, *inline strings* y valores (para términos)."""
    s = _NS["s"]
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            for si in _xml(archive, "xl/sharedStrings.xml").iter(f"{{{s}}}si"):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{s}}}t")))
        workbook = _xml(archive, "xl/workbook.xml")
        rels = _xml(archive, "xl/_rels/workbook.xml.rels")
        targets = {
            rel.get("Id"): rel.get("Target", "")
            for rel in rels.iter(f"{{{_NS['rel']}}}Relationship")
        }
        units = []
        for sheet in workbook.iter(f"{{{s}}}sheet"):
            target = targets.get(sheet.get(f"{{{_NS['r']}}}id"), "")
            member = str(PurePosixPath("xl") / target) if not target.startswith("/") else target[1:]
            if member not in names:
                continue
            values: list[str] = []
            for cell in _xml(archive, member).iter(f"{{{s}}}c"):
                kind = cell.get("t")
                if kind == "s":
                    v = cell.find(f"{{{s}}}v")
                    if v is not None and v.text is not None and v.text.isdigit():
                        idx = int(v.text)
                        values.append(shared[idx] if idx < len(shared) else "")
                elif kind == "inlineStr":
                    values.append("".join(t.text or "" for t in cell.iter(f"{{{s}}}t")))
                else:
                    v = cell.find(f"{{{s}}}v")
                    if v is not None and v.text:
                        values.append(v.text)
            units.append(
                ReferenceUnit(sheet.get("name", "?"), LocatorKind.SHEETS, "\n".join(values))
            )
    return ReferenceText(
        "ooxml-xml", tuple(units), note="cifras no comparables (seriales/fracciones)"
    )


# ------------------------------------------------------------------ HTML y texto


class _TextOnly(HTMLParser):
    _SKIP = frozenset({"script", "style", "noscript", "template"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._SKIP:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self.parts.append(data)


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def extract_html(path: Path) -> ReferenceText:
    parser = _TextOnly()
    parser.feed(_read_text(path))
    unit = ReferenceUnit("document", LocatorKind.SECTION, " ".join(parser.parts))
    return ReferenceText("html-strip", (unit,))


def extract_plain(path: Path) -> ReferenceText:
    unit = ReferenceUnit("document", LocatorKind.SECTION, _read_text(path))
    return ReferenceText("plain", (unit,))


# ------------------------------------------------------------------ despachador (puerto)


class CompositeReferenceExtractor:
    """Implementa ``ReferenceExtractor``. Imágenes y formatos sin extractor ⇒ ``None``."""

    def __init__(self, pdf: PdfTextExtractor | None = None) -> None:
        self.pdf = pdf or PdfTextExtractor()

    def supports(self, source_format: SourceFormat) -> bool:
        return source_format in {
            SourceFormat.PDF,
            SourceFormat.DOCX,
            SourceFormat.XLSX,
            SourceFormat.PPTX,
            SourceFormat.HTML,
            SourceFormat.MARKDOWN,
            SourceFormat.CSV,
            SourceFormat.TXT,
        }

    def extract(self, path: Path, source_format: SourceFormat) -> ReferenceText | None:
        match source_format:
            case SourceFormat.PDF:
                return self.pdf.extract(path)
            case SourceFormat.DOCX:
                return extract_docx(path)
            case SourceFormat.XLSX:
                return extract_xlsx(path)
            case SourceFormat.PPTX:
                return extract_pptx(path)
            case SourceFormat.HTML:
                return extract_html(path)
            case SourceFormat.MARKDOWN | SourceFormat.CSV | SourceFormat.TXT:
                return extract_plain(path)
            case _:
                return None
