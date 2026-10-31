"""Ingesta por lotes (guía §10): qué archivos de una lista de rutas entran a la cola.

Se recorre el disco local (la CLI); la API sigue recibiendo un archivo por petición. El orden es
determinista para que dos corridas sobre la misma carpeta asignen los mismos ``DOC-…`` en orden.
"""

from __future__ import annotations

import fnmatch
import hashlib
from collections.abc import Iterable, Sequence
from pathlib import Path

# Ocultos (.git, .DS_Store…), bloqueos de Office (~$x.docx) y temporales de editores (x~).
_SKIP_PREFIXES = (".", "~$")
_SKIP_SUFFIXES = ("~", ".tmp", ".part", ".crdownload")


def _skipped(path: Path, root: Path) -> bool:
    parts = path.relative_to(root).parts if path != root else (path.name,)
    return any(p.startswith(_SKIP_PREFIXES) for p in parts) or path.name.endswith(_SKIP_SUFFIXES)


def _matches(path: Path, patterns: Sequence[str]) -> bool:
    return any(
        fnmatch.fnmatch(path.name, p) or fnmatch.fnmatch(path.as_posix(), p) for p in patterns
    )


def expand_inputs(
    paths: Iterable[Path],
    *,
    recursive: bool = False,
    include: Sequence[str] = (),
    exclude: Sequence[str] = (),
) -> list[Path]:
    """Archivos a ingerir, sin repetir y en orden estable.

    * Un archivo dado explícitamente siempre entra (salvo que ``exclude`` lo descarte).
    * Una carpeta aporta sus archivos (todos sus niveles con ``recursive``), sin ocultos ni
      temporales; ``include`` limita por nombre (``*.pdf``) o ruta, ``exclude`` descarta.
    """
    found: dict[Path, None] = {}
    for path in paths:
        if path.is_dir():
            walker = path.rglob("*") if recursive else path.glob("*")
            for child in sorted(walker):
                if not child.is_file() or _skipped(child, path):
                    continue
                if include and not _matches(child, include):
                    continue
                if exclude and _matches(child, exclude):
                    continue
                found.setdefault(child.resolve(), None)
        elif path.is_file() and not (exclude and _matches(path, exclude)):
            found.setdefault(path.resolve(), None)
    return list(found)


def file_sha256(path: Path) -> str:
    """Hash por bloques: no carga el archivo en memoria para decidir si ya es conocido."""
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()
