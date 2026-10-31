"""Detector de formato por firma de bytes (Q11: sin libmagic). La extensión es solo una pista."""

from __future__ import annotations

import csv
import re
import zipfile
from pathlib import Path

from wiki_agentica.application.ports.format_detection import DetectedFormat
from wiki_agentica.domain.states import SourceFormat

MIME: dict[SourceFormat, str] = {
    SourceFormat.PDF: "application/pdf",
    SourceFormat.DOCX: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    SourceFormat.XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    SourceFormat.PPTX: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    SourceFormat.HTML: "text/html",
    SourceFormat.MARKDOWN: "text/markdown",
    SourceFormat.CSV: "text/csv",
    SourceFormat.TXT: "text/plain",
    SourceFormat.PNG: "image/png",
    SourceFormat.JPEG: "image/jpeg",
    SourceFormat.TIFF: "image/tiff",
    SourceFormat.BMP: "image/bmp",
    SourceFormat.WEBP: "image/webp",
    SourceFormat.LEGACY_OLE: "application/x-ole-storage",
}

_OOXML_PARTS: tuple[tuple[str, SourceFormat], ...] = (
    ("word/document.xml", SourceFormat.DOCX),
    ("xl/workbook.xml", SourceFormat.XLSX),
    ("ppt/presentation.xml", SourceFormat.PPTX),
)
_TEXT_HINTS = {
    "md": SourceFormat.MARKDOWN,
    "markdown": SourceFormat.MARKDOWN,
    "csv": SourceFormat.CSV,
    "txt": SourceFormat.TXT,
    "html": SourceFormat.HTML,
    "htm": SourceFormat.HTML,
}
_HTML_RE = re.compile(rb"<!doctype\s+html|<html[\s>]|<body[\s>]|<head[\s>]", re.I)
_MD_RE = re.compile(r"^(#{1,6}\s+\S|[-*+]\s+\S|\d+\.\s+\S|\|.*\|\s*$|```)", re.M)
_HEAD_BYTES = 64 * 1024


class SignatureFormatDetector:
    def detect(self, path: Path, *, name_hint: str | None = None) -> DetectedFormat | None:
        with path.open("rb") as handle:
            head = handle.read(_HEAD_BYTES)
        if not head:
            return None
        binary = self._binary(path, head)
        if binary is not None:
            return binary
        return self._text(head, name_hint or path.name)

    # -------------------------------------------------------------- binarios

    def _binary(self, path: Path, head: bytes) -> DetectedFormat | None:
        found: SourceFormat | None = None
        method = "signature"
        if b"%PDF-" in head[:1024]:
            found = SourceFormat.PDF
        elif head.startswith(b"\x89PNG\r\n\x1a\n"):
            found = SourceFormat.PNG
        elif head.startswith(b"\xff\xd8\xff"):
            found = SourceFormat.JPEG
        elif head[:4] in (b"II*\x00", b"MM\x00*"):
            found = SourceFormat.TIFF
        elif head.startswith(b"BM") and len(head) > 26:
            found = SourceFormat.BMP
        elif head[:4] == b"RIFF" and head[8:12] == b"WEBP":
            found = SourceFormat.WEBP
        elif head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
            found = SourceFormat.LEGACY_OLE
        elif head.startswith(b"PK\x03\x04"):
            found = self._ooxml(path)
            method = "ooxml-manifest"
            if found is None:
                return None  # ZIP que no es OOXML (ODF, EPUB…): no admitido en el MVP
        return DetectedFormat(found, MIME[found], method) if found else None

    @staticmethod
    def _ooxml(path: Path) -> SourceFormat | None:
        try:
            with zipfile.ZipFile(path) as archive:
                names = set(archive.namelist())
        except zipfile.BadZipFile:
            return None
        if "[Content_Types].xml" not in names:
            return None
        for part, fmt in _OOXML_PARTS:
            if part in names:
                return fmt
        return None

    # -------------------------------------------------------------- texto

    def _text(self, head: bytes, name: str) -> DetectedFormat | None:
        if b"\x00" in head:
            return None
        try:
            text = head.decode("utf-8-sig")
        except UnicodeDecodeError:
            # Puede estar cortado a mitad de un carácter multibyte al final del bloque
            try:
                text = head[:-3].decode("utf-8-sig")
            except UnicodeDecodeError:
                return None
        if _HTML_RE.search(head[:4096]):
            return DetectedFormat(SourceFormat.HTML, MIME[SourceFormat.HTML], "signature")
        suffix = Path(name).suffix.lower().lstrip(".")
        if suffix in _TEXT_HINTS and _TEXT_HINTS[suffix] is not SourceFormat.HTML:
            fmt = _TEXT_HINTS[suffix]
            return DetectedFormat(fmt, MIME[fmt], "extension-hint")
        fmt = self._guess_text(text)
        return DetectedFormat(fmt, MIME[fmt], "text-heuristic")

    @staticmethod
    def _guess_text(text: str) -> SourceFormat:
        lines = [line for line in text.splitlines()[:50] if line.strip()]
        if len(_MD_RE.findall(text)) >= 2:
            return SourceFormat.MARKDOWN
        if len(lines) >= 2:
            try:
                dialect = csv.Sniffer().sniff("\n".join(lines[:20]), delimiters=",;\t")
                counts = {line.count(dialect.delimiter) for line in lines[:20]}
                if len(counts) == 1 and counts.pop() > 0:
                    return SourceFormat.CSV
            except csv.Error:
                pass
        return SourceFormat.TXT
