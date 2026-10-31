"""Formato y parseo de identificadores estables.

* ``doc_id``: ``DOC-000001`` (único global).
* ``chunk_id``: ``DOC-000001@v1#c0003``.
* ``section_id``: ``s0001``.
* ``job_id``: ``JOB-<26 caracteres ULID>`` (lo genera el puerto ``IdGenerator``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from wiki_agentica.domain.errors import InvalidIdentifierError

_DOC_RE = re.compile(r"^DOC-(\d{6,})$")
_CHUNK_RE = re.compile(r"^(DOC-\d{6,})@v(\d+)#c(\d{4,})$")
_SECTION_RE = re.compile(r"^s(\d{4,})$")
_JOB_RE = re.compile(r"^JOB-[0-9A-HJKMNP-TV-Z]{26}$")
CHUNK_ID_PATTERN = re.compile(r"DOC-\d{6,}@v\d+#c\d{4,}")


def format_doc_id(sequence: int) -> str:
    if sequence < 1:
        raise InvalidIdentifierError(f"secuencia de documento inválida: {sequence}")
    return f"DOC-{sequence:06d}"


def parse_doc_id(doc_id: str) -> int:
    match = _DOC_RE.match(doc_id)
    if match is None:
        raise InvalidIdentifierError(f"doc_id inválido: {doc_id!r}")
    return int(match.group(1))


def format_section_id(ordinal: int) -> str:
    if ordinal < 1:
        raise InvalidIdentifierError(f"ordinal de sección inválido: {ordinal}")
    return f"s{ordinal:04d}"


def is_section_id(value: str) -> bool:
    return _SECTION_RE.match(value) is not None


def is_job_id(value: str) -> bool:
    return _JOB_RE.match(value) is not None


@dataclass(frozen=True, slots=True)
class ChunkRef:
    doc_id: str
    version: int
    ordinal: int

    def __str__(self) -> str:
        return format_chunk_id(self.doc_id, self.version, self.ordinal)


def format_chunk_id(doc_id: str, version: int, ordinal: int) -> str:
    parse_doc_id(doc_id)
    if version < 1 or ordinal < 0:
        raise InvalidIdentifierError(f"versión/ordinal inválidos: v{version} c{ordinal}")
    return f"{doc_id}@v{version}#c{ordinal:04d}"


def parse_chunk_id(chunk_id: str) -> ChunkRef:
    match = _CHUNK_RE.match(chunk_id)
    if match is None:
        raise InvalidIdentifierError(f"chunk_id inválido: {chunk_id!r}")
    return ChunkRef(match.group(1), int(match.group(2)), int(match.group(3)))


def find_chunk_ids(text: str) -> list[str]:
    """Extrae ``chunk_id`` citados en un texto, en orden y sin repetir."""
    return list(dict.fromkeys(CHUNK_ID_PATTERN.findall(text)))
