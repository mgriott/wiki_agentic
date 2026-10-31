"""Reescritura de la página Obsidian de un documento (F2-E3, ADR-021).

El *front matter* se lee con YAML tolerante (Obsidian reordena y reformatea las propiedades): las
claves del sistema se regeneran y las del usuario se conservan. Nunca se pisa una edición manual del
cuerpo: si su hash no coincide con el registrado, la página no se toca (eso es F2-E4).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import yaml

from wiki_agentica.application.ports.storage import PageWriteResult
from wiki_agentica.domain.vault import (
    SYSTEM_KEYS,
    body_sha256,
    compose_page,
    render_front_matter,
    split_page,
)

BODY_CHANGED = "el cuerpo cambió desde la última publicación (¿edición manual?): no se sobrescribe"


def parse_front_matter(text: str | None) -> tuple[dict[str, Any], str | None]:
    if not text:
        return {}, None
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        return {}, f"front matter ilegible, se regenera ({exc.__class__.__name__})"
    if not isinstance(data, dict):
        return {}, "front matter sin forma de diccionario, se regenera"
    return {str(k): v for k, v in data.items()}, None


def rewrite_page(
    current: str,
    system: Mapping[str, Any],
    header: str,
    related: str | None,
    expected_body_sha256: str,
) -> tuple[str | None, PageWriteResult]:
    """Devuelve el texto nuevo (``None`` si no hay que escribir) y el resultado."""
    parts = split_page(current)
    if body_sha256(parts.body) != expected_body_sha256:
        return None, PageWriteResult(written=False, skipped_reason=BODY_CHANGED)
    existing, warning = parse_front_matter(parts.front_matter)
    user = {k: v for k, v in existing.items() if k not in SYSTEM_KEYS}
    restored = tuple(
        k for k in SYSTEM_KEYS if k in existing and _norm(existing[k]) != _norm(system[k])
    )
    page = compose_page(render_front_matter(system, user), header, parts.body, related)
    warnings = (warning,) if warning else ()
    result = PageWriteResult(
        written=page != current, user_properties=user, restored_keys=restored, warnings=warnings
    )
    return (page if result.written else None), result


def _norm(value: Any) -> str:
    return str(value)
