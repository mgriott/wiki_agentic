from __future__ import annotations

from pathlib import Path

import pytest

from tests.fixtures import generators as gen
from wiki_agentica.adapters.outbound.formats.signature_detector import SignatureFormatDetector
from wiki_agentica.domain.states import SourceFormat

detector = SignatureFormatDetector()


@pytest.mark.parametrize(
    ("factory", "expected"),
    [
        (gen.make_pdf, SourceFormat.PDF),
        (gen.make_docx, SourceFormat.DOCX),
        (gen.make_xlsx, SourceFormat.XLSX),
        (gen.make_pptx, SourceFormat.PPTX),
        (gen.make_png, SourceFormat.PNG),
        (gen.make_html, SourceFormat.HTML),
    ],
)
def test_real_files_detected_by_content_even_with_wrong_name(
    tmp_path: Path, factory, expected: SourceFormat
) -> None:
    path = factory(tmp_path / "archivo_con_nombre_engañoso.txt")
    detected = detector.detect(path)
    assert detected is not None
    assert detected.format is expected
    assert detected.method in {"signature", "ooxml-manifest"}


@pytest.mark.parametrize(
    ("head", "expected"),
    [
        (b"\xff\xd8\xff\xe0" + b"\x00" * 20, SourceFormat.JPEG),
        (b"II*\x00" + b"\x00" * 20, SourceFormat.TIFF),
        (b"MM\x00*" + b"\x00" * 20, SourceFormat.TIFF),
        (b"BM" + b"\x00" * 40, SourceFormat.BMP),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", SourceFormat.WEBP),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 20, SourceFormat.LEGACY_OLE),
    ],
)
def test_binary_signatures(tmp_path: Path, head: bytes, expected: SourceFormat) -> None:
    path = tmp_path / "x.bin"
    path.write_bytes(head)
    detected = detector.detect(path)
    assert detected is not None
    assert detected.format is expected


def test_text_formats(tmp_path: Path) -> None:
    md = tmp_path / "sin_extension"
    md.write_text("# Título\n\n- uno\n- dos\n", encoding="utf-8")
    assert detector.detect(md).format is SourceFormat.MARKDOWN  # type: ignore[union-attr]
    csv = tmp_path / "datos"
    csv.write_text("a;b;c\n1;2;3\n4;5;6\n", encoding="utf-8")
    assert detector.detect(csv).format is SourceFormat.CSV  # type: ignore[union-attr]
    txt = tmp_path / "nota"
    txt.write_text("Una nota cualquiera sin estructura.\n", encoding="utf-8")
    assert detector.detect(txt).format is SourceFormat.TXT  # type: ignore[union-attr]
    hinted = tmp_path / "x.csv"
    hinted.write_text("solo texto", encoding="utf-8")
    detected = detector.detect(hinted)
    assert detected is not None
    assert (detected.format, detected.method) == (SourceFormat.CSV, "extension-hint")


def test_unrecognized_content(tmp_path: Path) -> None:
    empty = tmp_path / "vacio.pdf"
    empty.write_bytes(b"")
    assert detector.detect(empty) is None
    binary = tmp_path / "x.pdf"
    binary.write_bytes(b"\x00\x01\x02garbage\x00")
    assert detector.detect(binary) is None
    other_zip = tmp_path / "x.zip"
    import zipfile

    with zipfile.ZipFile(other_zip, "w") as z:
        z.writestr("hola.txt", "x")
    assert detector.detect(other_zip) is None
