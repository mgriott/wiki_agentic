"""Relaciones entre documentos de la wiki (§15.2). Puro.

* ``explicit_link``: enlaces Markdown ``[texto](DOC-…)`` o wikilinks ``[[DOC-…]]`` / ``[[Título]]``
  del documento que apuntan a otro documento del workspace (fuera de bloques de código).
* ``lexical_similarity``: vecinos por BM25 usando título y encabezados como consulta. Se etiqueta
  como lo que es: similitud léxica, no un grafo de conocimiento.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence

from wiki_agentica.domain.models import Relation, SearchHit

EXPLICIT_LINK = "explicit_link"
LEXICAL_SIMILARITY = "lexical_similarity"
BACKLINK = "backlink"

_LINK_RE = re.compile(r"\]\(\s*<?([^)\s>]*?(DOC-\d{6,})(?:\.md|\.yaml)?(?:#[^)\s>]*)?)>?\s*\)")


# [[destino]], [[destino|alias]], [[destino#sección]] o [[destino#sección|alias]]; ![[…]] incrusta
_WIKILINK_RE = re.compile(r"!?\[\[([^\[\]|#\n]+)(?:#[^\[\]|\n]*)?(?:\|[^\[\]\n]*)?\]\]")
_DOC_ID_RE = re.compile(r"^(?:.*/)?(DOC-\d{6,})(?:\.md)?$")
_FENCE_RE = re.compile(r"^(```|~~~).*?^\1[^\n]*$", re.MULTILINE | re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")


def _without_code(markdown: str) -> str:
    """Los enlaces de ejemplo dentro de código no son relaciones."""
    return _INLINE_CODE_RE.sub(" ", _FENCE_RE.sub(" ", markdown))


def title_key(title: str) -> str:
    """Clave para resolver ``[[Título]]``: sin mayúsculas ni espacios repetidos."""
    return " ".join(title.casefold().split())


def explicit_links(
    src_doc: str,
    markdown: str,
    known: Collection[str],
    titles: Mapping[str, str] | None = None,
) -> list[Relation]:
    """``titles``: ``title_key(título) → doc_id`` para resolver wikilinks por título."""
    text = _without_code(markdown)
    candidates: list[tuple[int, str | None, str]] = [
        (m.start(), m.group(2), m.group(0)) for m in _LINK_RE.finditer(text)
    ]
    for match in _WIKILINK_RE.finditer(text):
        name = match.group(1).strip()
        by_id = _DOC_ID_RE.match(name)
        target = by_id.group(1) if by_id else (titles or {}).get(title_key(name))
        candidates.append((match.start(), target, match.group(0)))
    found: dict[str, str] = {}
    for _position, target, evidence in sorted(candidates, key=lambda c: c[0]):  # orden de aparición
        if target and target != src_doc and target in known and target not in found:
            found[target] = evidence[:200]
    return [Relation(src_doc, dst, EXPLICIT_LINK, evidence) for dst, evidence in found.items()]


def similarity_query(title: str, headings: Iterable[str], max_terms: int = 30) -> str:
    """Consulta léxica a partir del título y los encabezados (sin repetir términos)."""
    words: list[str] = []
    for text in (title, *headings):
        for word in re.findall(r"[^\W_]{3,}", text):
            if word.lower() not in (w.lower() for w in words):
                words.append(word)
    return " ".join(words[:max_terms])


def lexical_neighbours(
    src_doc: str, hits: Sequence[SearchHit], *, limit: int = 3
) -> list[Relation]:
    """Agrega los aciertos por documento (suma de BM25) y devuelve los ``limit`` mejores."""
    scores: dict[str, float] = defaultdict(float)
    for hit in hits:
        if hit.doc_id != src_doc:
            scores[hit.doc_id] += hit.score
    best = sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:limit]
    return [
        Relation(src_doc, doc_id, LEXICAL_SIMILARITY, f"bm25={score:.3f}") for doc_id, score in best
    ]
