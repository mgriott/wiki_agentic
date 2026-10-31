"""Conversión de objetos del dominio a JSON plano (informes, archivos de trabajo, checkpoints)."""

from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from datetime import datetime
from enum import Enum
from typing import Any

from wiki_agentica.domain.models import Chunk, Locator, ReferenceText, ReferenceUnit
from wiki_agentica.domain.states import LocatorKind


def plain(value: Any) -> Any:
    """Dataclasses/enums/fechas/tuplas → tipos JSON."""
    if is_dataclass(value) and not isinstance(value, type):
        return plain(asdict(value))
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [plain(v) for v in value]
    return value


def dumps(value: Any) -> bytes:
    return json.dumps(plain(value), ensure_ascii=False, indent=1).encode("utf-8")


def chunk_to_dict(chunk: Chunk) -> dict[str, Any]:
    data = plain(chunk)
    data["chunk_id"] = chunk.chunk_id
    data["locator"] = {"kind": chunk.locator.kind.value, **chunk.locator.to_dict()}
    return dict(data)


def chunk_from_dict(data: dict[str, Any]) -> Chunk:
    loc = data["locator"]
    locator = Locator(
        LocatorKind(loc["kind"]),
        pages=tuple(loc.get("pages", ())),
        sheets=tuple(loc.get("sheets", ())),
        slides=tuple(loc.get("slides", ())),
    )
    return Chunk(
        doc_id=data["doc_id"],
        version=data["version"],
        ordinal=data["ordinal"],
        section_id=data["section_id"],
        heading_path=tuple(data["heading_path"]),
        content=data["content"],
        char_start=data["char_start"],
        char_end=data["char_end"],
        locator=locator,
        source_sha256=data["source_sha256"],
        strategy=data["strategy"],
    )


def reference_to_dict(reference: ReferenceText) -> dict[str, Any]:
    return dict(plain(reference))


def reference_from_dict(data: dict[str, Any]) -> ReferenceText:
    units = tuple(
        ReferenceUnit(u["label"], LocatorKind(u["kind"]), u["text"]) for u in data["units"]
    )
    return ReferenceText(data["tool"], units, data.get("note", ""))
