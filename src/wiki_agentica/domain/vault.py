"""Página Obsidian de un documento (F2-E3, ADR-021). Puro.

Una página es::

    ---
    <front matter: claves del sistema + claves del usuario>
    ---
    <!-- wiki:header:start -->
    > Original: [...](...) · v1 · verificado
    <!-- wiki:header:end -->

    <cuerpo canónico>
    <!-- wiki:related:start -->
    ## Relacionados
    ...
    <!-- wiki:related:end -->

**Invariante:** ``split_page(compose_page(fm, header, body, related)).body == body`` byte a byte.
El hash del contenido (``content.sha256``), la fidelidad y los ``char_start``/``char_end`` de los
fragmentos se calculan siempre sobre el cuerpo, así que envolverlo no invalida nada de lo publicado.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

FM_DELIMITER = "---"
HEADER_START = "<!-- wiki:header:start -->"
HEADER_END = "<!-- wiki:header:end -->"
RELATED_START = "<!-- wiki:related:start -->"
RELATED_END = "<!-- wiki:related:end -->"

# Claves del front matter que regenera el sistema; cualquier otra es del usuario y se conserva.
SYSTEM_KEYS: tuple[str, ...] = (
    "id",
    "title",
    "type",
    "source",
    "format",
    "version",
    "verification",
    "published",
)


@dataclass(frozen=True, slots=True)
class PageParts:
    front_matter: str | None  # texto YAML sin los delimitadores
    header: str | None
    body: str
    related: str | None

    @property
    def wrapped(self) -> bool:
        return self.front_matter is not None


def body_sha256(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def compose_page(front_matter: str, header: str, body: str, related: str | None) -> str:
    fm = front_matter if front_matter.endswith("\n") else front_matter + "\n"
    page = f"{FM_DELIMITER}\n{fm}{FM_DELIMITER}\n{HEADER_START}\n{header}\n{HEADER_END}\n\n{body}"
    if related:
        page += f"\n{RELATED_START}\n{related}\n{RELATED_END}\n"
    return page


def split_page(text: str) -> PageParts:
    """Separa una página en sus partes. Un archivo sin envoltorio (cuerpo canónico solo) se devuelve
    como cuerpo, sin tocar: así conviven las páginas migradas y las que no."""
    opening = f"{FM_DELIMITER}\n"
    if not text.startswith(opening):
        return PageParts(None, None, text, None)
    closing = f"\n{FM_DELIMITER}\n{HEADER_START}\n"
    end = text.find(closing, len(opening) - 1)
    if end == -1:  # no es un envoltorio nuestro (p. ej. un cuerpo que empieza con una regla ---)
        return PageParts(None, None, text, None)
    front_matter = text[len(opening) : end + 1]
    rest = text[end + len(closing) :]
    header_close = f"\n{HEADER_END}\n\n"
    cut = rest.find(header_close)
    if cut == -1:
        return PageParts(None, None, text, None)
    header = rest[:cut]
    body = rest[cut + len(header_close) :]
    related = None
    tail_open = f"\n{RELATED_START}\n"
    tail_close = f"\n{RELATED_END}\n"
    start = body.rfind(tail_open)
    if start != -1 and body.endswith(tail_close):
        related = body[start + len(tail_open) : -len(tail_close)]
        body = body[:start]
    return PageParts(front_matter, header, body, related)


def system_properties(meta: Mapping[str, Any], source_link: str) -> dict[str, Any]:
    """Claves del sistema del front matter, derivadas del YAML *sidecar*."""
    publication = meta.get("publication", {})
    return {
        "id": meta["id"],
        "title": meta["title"],
        "type": "document",
        "source": source_link,
        "format": meta["source"]["format"],
        "version": meta["version"]["number"],
        "verification": publication.get("verification", "unverified"),
        "published": publication.get("published_at"),
    }


def render_front_matter(system: Mapping[str, Any], user: Mapping[str, Any]) -> str:
    """YAML válido sin dependencias: cada valor se escribe como escalar o lista JSON (YAML ⊇ JSON).
    Primero las claves del sistema, en orden fijo; después las del usuario, en su orden."""
    lines = [f"{key}: {json.dumps(system[key], ensure_ascii=False)}" for key in SYSTEM_KEYS]
    lines += [
        f"{key}: {json.dumps(value, ensure_ascii=False, default=str)}"
        for key, value in user.items()
        if key not in SYSTEM_KEYS
    ]
    return "\n".join(lines) + "\n"


def render_header(source_name: str, source_link: str, version: int, verification: str) -> str:
    label = "verificado" if verification == "verified" else "sin verificar"
    return (
        f"> Original: [{_escape(source_name)}]({link_target(source_link)}) · v{version} · {label}"
    )


@dataclass(frozen=True, slots=True)
class RelatedLink:
    doc_id: str
    title: str
    kind: str


_RELATION_LABELS = {
    "lexical_similarity": "similitud léxica",
    "explicit_link": "enlace explícito",
    "backlink": "lo enlaza",
}


def render_related(links: Sequence[RelatedLink]) -> str | None:
    if not links:
        return None
    lines = ["## Relacionados", ""]
    for link in sorted(links, key=lambda x: (x.doc_id, x.kind)):
        label = _RELATION_LABELS.get(link.kind, link.kind)
        lines.append(f"- [{_escape(link.title)}]({link.doc_id}.md) — {label}")
    return "\n".join(lines)


def relative_link(from_dir: str, target: str) -> str:
    """Ruta relativa POSIX entre dos rutas relativas a la raíz de datos (sin ``os.path``)."""
    origin = [p for p in from_dir.split("/") if p]
    parts = [p for p in target.split("/") if p]
    common = 0
    while common < min(len(origin), len(parts)) and origin[common] == parts[common]:
        common += 1
    return "/".join([".."] * (len(origin) - common) + parts[common:])


def link_target(path: str) -> str:
    """Destino de enlace Markdown: con espacios o paréntesis va entre ``<…>`` (CommonMark)."""
    return f"<{path}>" if any(c in path for c in " ()<>") else path


def _escape(text: str) -> str:
    return text.replace("[", "\\[").replace("]", "\\]")
