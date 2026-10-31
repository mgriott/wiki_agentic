"""Resúmenes jerárquicos generados (ADR-030). Puro: agrupar fragmentos, ids cortos y validar citas.

Un resumen es una VISTA GENERADA, no texto del original: orienta al agente en preguntas amplias
("¿qué es…?", "¿de qué trata…?") y cada afirmación remite a fragmentos reales con ``[cNNNN]``. Nunca
se cita directamente: para citar, el agente lee los fragmentos que el resumen indica.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from wiki_agentica.domain.models import Chunk

PROMPT_VERSION = "summaries-v1"
DOCUMENT_LEVEL = "document"
PASSAGE_LEVEL = "passage"
_SHORT_RE = re.compile(r"\[\s*(c\d{4,})\s*\]")
_SHORT_LIST_RE = re.compile(r"\[\s*(c\d{4,}(?:\s*[,;]\s*c\d{4,})+)\s*\]")


@dataclass(frozen=True, slots=True)
class ChunkGroup:
    """Pasaje: fragmentos consecutivos que se resumen juntos."""

    group_id: str
    chunks: tuple[Chunk, ...]

    @property
    def chunk_ids(self) -> tuple[str, ...]:
        return tuple(c.chunk_id for c in self.chunks)

    @property
    def heading_path(self) -> tuple[str, ...]:
        return self.chunks[0].heading_path


@dataclass(frozen=True, slots=True)
class PassageSummary:
    group_id: str
    chunk_ids: tuple[str, ...]
    heading_path: tuple[str, ...]
    text: str  # con citas cortas [cNNNN]
    cited: tuple[str, ...]  # chunk_ids completos citados, en orden de aparición

    def to_dict(self) -> dict[str, Any]:
        return {
            "group_id": self.group_id,
            "chunk_ids": list(self.chunk_ids),
            "heading_path": list(self.heading_path),
            "text": self.text,
            "cited": list(self.cited),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> PassageSummary:
        return cls(
            str(data["group_id"]),
            tuple(data["chunk_ids"]),
            tuple(data["heading_path"]),
            str(data["text"]),
            tuple(data["cited"]),
        )


@dataclass(frozen=True, slots=True)
class DocumentSummaries:
    doc_id: str
    version: int
    body_sha256: str  # cuerpo resumido: si cambia, el resumen queda desactualizado
    model: str
    created_at: str
    document: PassageSummary | None  # group_id "doc"
    passages: tuple[PassageSummary, ...]
    prompt_version: str = PROMPT_VERSION
    skipped: tuple[str, ...] = field(default=())  # pasajes sin resumen válido

    def to_dict(self) -> dict[str, Any]:
        return {
            "generated": True,  # vista generada por un LLM: no es texto del original
            "doc_id": self.doc_id,
            "version": self.version,
            "body_sha256": self.body_sha256,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "created_at": self.created_at,
            "document": self.document.to_dict() if self.document else None,
            "passages": [p.to_dict() for p in self.passages],
            "skipped": list(self.skipped),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> DocumentSummaries:
        document = data.get("document")
        return cls(
            doc_id=str(data["doc_id"]),
            version=int(data["version"]),
            body_sha256=str(data["body_sha256"]),
            model=str(data["model"]),
            created_at=str(data["created_at"]),
            document=PassageSummary.from_dict(document) if document else None,
            passages=tuple(PassageSummary.from_dict(p) for p in data.get("passages", [])),
            prompt_version=str(data.get("prompt_version", PROMPT_VERSION)),
            skipped=tuple(data.get("skipped", [])),
        )


def group_chunks(chunks: Sequence[Chunk], max_chars: int = 9000) -> list[ChunkGroup]:
    """Pasajes de fragmentos consecutivos de hasta ``max_chars``. Si el pasaje ya va por la mitad,
    se prefiere cortar donde cambia la sección; un fragmento nunca se parte."""
    groups: list[list[Chunk]] = []
    current: list[Chunk] = []
    size = 0
    for chunk in sorted(chunks, key=lambda c: c.ordinal):
        length = len(chunk.content)
        new_section = bool(current) and chunk.section_id != current[-1].section_id
        if current and (size + length > max_chars or (new_section and size >= max_chars // 2)):
            groups.append(current)
            current, size = [], 0
        current.append(chunk)
        size += length
    if current:
        groups.append(current)
    return [ChunkGroup(f"g{n:03d}", tuple(g)) for n, g in enumerate(groups, start=1)]


def short_id(chunk_id: str) -> str:
    """``DOC-000003@v1#c0051`` → ``c0051``: el prompt gasta menos tokens y el modelo copia mejor."""
    return chunk_id.rsplit("#", 1)[-1]


def validate_summary(
    text: str, allowed: Mapping[str, str], *, min_words: int = 25, max_words: int = 600
) -> tuple[str, tuple[str, ...], list[str]]:
    """Normaliza las citas del resumen y descarta las ajenas a ``allowed`` (corto → completo).

    Devuelve ``(texto, chunk_ids citados, problemas)``. Sin citas válidas, o con una longitud fuera
    de rango, hay problemas: el resumen no se acepta.
    """
    problems: list[str] = []
    # [c0001, c0002] → [c0001] [c0002]
    clean = _SHORT_LIST_RE.sub(
        lambda m: " ".join(f"[{s.strip()}]" for s in re.split(r"[,;]", m.group(1))), text.strip()
    )
    cited: dict[str, None] = {}
    invalid: list[str] = []

    def keep(match: re.Match[str]) -> str:
        short = match.group(1)
        if short in allowed:
            cited.setdefault(allowed[short], None)
            return f"[{short}]"
        invalid.append(short)
        return ""

    clean = re.sub(r"[ \t]+([.,;:])", r"\1", _SHORT_RE.sub(keep, clean))
    clean = re.sub(r"[ \t]{2,}", " ", clean).strip()
    if invalid:
        problems.append(f"citas fuera del pasaje descartadas: {', '.join(sorted(set(invalid)))}")
    words = len(clean.split())
    if not cited:
        problems.append("sin citas válidas")
    if words < min_words:
        problems.append(f"demasiado corto ({words} palabras)")
    if words > max_words:
        problems.append(f"demasiado largo ({words} palabras)")
    return clean, tuple(cited), problems


def accepted(problems: Sequence[str]) -> bool:
    """Las citas descartadas son tolerables; lo demás invalida el resumen."""
    return all(p.startswith("citas fuera del pasaje") for p in problems)
