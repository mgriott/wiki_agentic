"""Página de inicio de la wiki de un workspace (``index.md``, §15.2): el MOC de la bóveda Obsidian
(F2-E3). Pura."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from wiki_agentica.domain.vault import link_target

_MD_LINK_RE = re.compile(r"\]\(([^)\s#]+\.md)(?:#[^)]*)?\)")


@dataclass(frozen=True, slots=True)
class WikiEntry:
    doc_id: str
    title: str
    source_format: str
    published_at: datetime
    verified: bool
    chunk_count: int
    source_link: str = ""  # ruta relativa al original, desde el workspace


@dataclass(frozen=True, slots=True)
class BrokenLink:
    page: str  # ruta relativa al workspace
    target: str


def markdown_links(text: str) -> list[str]:
    """Destinos ``.md`` relativos de los enlaces Markdown estándar de un texto."""
    return [t for t in _MD_LINK_RE.findall(text) if "://" not in t]


def render_index(
    workspace: str,
    entries: Sequence[WikiEntry],
    notes: Sequence[str] = (),
    broken: Sequence[BrokenLink] = (),
) -> str:
    lines = [
        f"# Wiki — {workspace}",
        "",
        "> Página generada automáticamente al publicar. No editar a mano: se regenera.",
        "",
    ]
    if not entries:
        lines += ["_Aún no hay documentos publicados._", ""]
    by_format: dict[str, list[WikiEntry]] = {}
    for entry in entries:
        by_format.setdefault(entry.source_format, []).append(entry)
    for fmt in sorted(by_format):
        lines += [
            f"## {fmt.upper()}",
            "",
            "| Documento | Título | Original | Publicado | Verificación | Fragmentos |",
            "|---|---|---|---|---|---|",
        ]
        for e in sorted(by_format[fmt], key=lambda x: (x.published_at, x.doc_id), reverse=True):
            title = e.title.replace("|", "\\|")
            check = "✅ verificado" if e.verified else "⚠️ sin verificar"
            original = f"[original]({link_target(e.source_link)})" if e.source_link else "—"
            lines.append(
                f"| [{e.doc_id}](knowledge/{e.doc_id}.md) | {title} | {original} | "
                f"{e.published_at:%Y-%m-%d %H:%M} | {check} | {e.chunk_count} |"
            )
        lines.append("")
    lines += ["## Notas", ""]
    lines += [f"- [{note.removeprefix('notes/')}]({note})" for note in notes] or [
        "_Sin notas. Crea archivos `.md` en `notes/`._"
    ]
    lines.append("")
    if broken:
        lines += ["## Enlaces rotos", ""]
        lines += [f"- `{b.page}` → `{b.target}`" for b in broken]
        lines.append("")
    return "\n".join(lines)
