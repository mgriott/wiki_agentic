"""Selección de archivos para la ingesta por lotes."""

from __future__ import annotations

import hashlib
from pathlib import Path

from wiki_agentica.application.use_cases.batch import expand_inputs, file_sha256


def _tree(root: Path) -> None:
    for rel in (
        "a.pdf",
        "b.md",
        ".oculto.md",
        "~$bloqueo.docx",
        "borrador.md~",
        "sub/c.txt",
        "sub/d.pdf",
        ".git/config",
    ):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(rel)


def test_folder_is_flat_unless_recursive(tmp_path: Path) -> None:
    _tree(tmp_path)
    flat = expand_inputs([tmp_path])
    assert [p.name for p in flat] == ["a.pdf", "b.md"]
    deep = expand_inputs([tmp_path], recursive=True)
    assert [p.relative_to(tmp_path.resolve()).as_posix() for p in deep] == [
        "a.pdf",
        "b.md",
        "sub/c.txt",
        "sub/d.pdf",
    ]


def test_include_exclude_and_explicit_files(tmp_path: Path) -> None:
    _tree(tmp_path)
    pdfs = expand_inputs([tmp_path], recursive=True, include=["*.pdf"])
    assert [p.name for p in pdfs] == ["a.pdf", "d.pdf"]
    no_sub = expand_inputs([tmp_path], recursive=True, exclude=["*/sub/*"])
    assert [p.name for p in no_sub] == ["a.pdf", "b.md"]
    # un archivo nombrado explícitamente entra aunque sea oculto, y no se repite
    hidden = tmp_path / ".oculto.md"
    both = expand_inputs([hidden, tmp_path, hidden])
    assert [p.name for p in both] == [".oculto.md", "a.pdf", "b.md"]


def test_file_sha256_matches_hashlib(tmp_path: Path) -> None:
    path = tmp_path / "x.bin"
    path.write_bytes(b"\x00\x01" * 100_000)
    assert file_sha256(path) == hashlib.sha256(path.read_bytes()).hexdigest()
