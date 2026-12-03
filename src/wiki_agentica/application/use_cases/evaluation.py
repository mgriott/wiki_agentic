"""Evaluación de la búsqueda aislada (F2-E5a): ``search_knowledge`` con la pregunta tal cual.

La evidencia del dataset se ancla por **cita textual** y se resuelve a fragmentos en tiempo de
evaluación, así que cambiar el chunking no obliga a rehacer el dataset.
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from wiki_agentica.application.ports import SearchIndex, SearchQuery
from wiki_agentica.domain.errors import DomainError
from wiki_agentica.domain.evaluation import (
    first_relevant_rank,
    ndcg_at,
    normalize_quote,
    percentile,
    precision_at,
    recall_at,
    reciprocal_rank,
)
from wiki_agentica.domain.identifiers import format_chunk_id

QUESTION_TYPES = frozenset(
    {
        "single_fact",
        "numeric_table",
        "multi_part",
        "multi_section",
        "cross_doc",
        "document_topic",  # "¿qué es X?" con X = tema del documento (temas-v1)
        "paraphrase",  # pregunta que no copia las palabras del pasaje (parafrasis-v1, ADR-031)
        "unanswerable",
    }
)
RECALL_KS = (1, 3, 5, 8, 20)
POOL = 20  # profundidad de la búsqueda; MRR y Recall@20 se miden sobre este ranking


class DatasetError(DomainError):
    pass


@dataclass(frozen=True, slots=True)
class GoldEvidence:
    doc_id: str
    quote: str
    grade: int = 2


@dataclass(frozen=True, slots=True)
class EvalItem:
    id: str
    question: str
    type: str
    answer_points: tuple[str, ...] = ()
    evidence: tuple[GoldEvidence, ...] = ()

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> EvalItem:
        try:
            item = cls(
                id=str(raw["id"]),
                question=str(raw["question"]),
                type=str(raw["type"]),
                answer_points=tuple(str(p) for p in raw.get("answer_points") or ()),
                evidence=tuple(
                    GoldEvidence(str(e["doc_id"]), str(e["quote"]), int(e.get("grade", 2)))
                    for e in raw.get("evidence") or ()
                ),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise DatasetError(f"ítem inválido {raw.get('id', '?')!r}: {exc}") from exc
        if item.type not in QUESTION_TYPES:
            raise DatasetError(f"{item.id}: tipo desconocido {item.type!r}")
        if item.type != "unanswerable" and not item.evidence:
            raise DatasetError(f"{item.id}: falta evidencia (solo 'unanswerable' puede no tenerla)")
        return item


def parse_dataset(raw: Sequence[Mapping[str, Any]]) -> list[EvalItem]:
    items = [EvalItem.from_dict(r) for r in raw]
    ids = [i.id for i in items]
    if len(ids) != len(set(ids)):
        raise DatasetError("ids repetidos en el dataset")
    return items


@dataclass(frozen=True, slots=True)
class ItemResult:
    id: str
    type: str
    first_rank: int | None
    recall: dict[int, float]
    precision: float
    ndcg: float
    rr: float
    latency_ms: float
    unresolved_quotes: tuple[str, ...] = ()
    gold_chunks: tuple[tuple[str, ...], ...] = ()


@dataclass(frozen=True, slots=True)
class SearchEvalReport:
    k: int
    mode: str
    items: tuple[ItemResult, ...]
    skipped: tuple[str, ...] = field(default=())  # unanswerable: no aplica a la búsqueda

    def summary(self) -> dict[str, Any]:
        scored = [i for i in self.items if not i.unresolved_quotes]
        n = len(scored) or 1
        latencies = [i.latency_ms for i in self.items]
        return {
            "questions": len(self.items),
            "scored": len(scored),
            "unresolved": [i.id for i in self.items if i.unresolved_quotes],
            "skipped_unanswerable": list(self.skipped),
            **{f"recall@{k}": round(sum(i.recall[k] for i in scored) / n, 4) for k in RECALL_KS},
            f"precision@{self.k}": round(sum(i.precision for i in scored) / n, 4),
            f"ndcg@{self.k}": round(sum(i.ndcg for i in scored) / n, 4),
            "mrr": round(sum(i.rr for i in scored) / n, 4),
            "latency_ms_p50": round(percentile(latencies, 50), 2),
            "latency_ms_p95": round(percentile(latencies, 95), 2),
        }


class GoldResolver:
    """Resuelve citas textuales a ``chunk_id`` de la versión publicada de cada documento."""

    def __init__(self, index: SearchIndex, workspace_id: str) -> None:
        self.index = index
        self.workspace_id = workspace_id
        self._texts: dict[str, list[tuple[str, str]]] = {}

    def _chunks(self, doc_id: str) -> list[tuple[str, str]]:
        if doc_id not in self._texts:
            docs = {d.doc_id: d for d in self.index.list_documents(self.workspace_id)}
            doc = docs.get(doc_id)
            ids = (
                [format_chunk_id(doc_id, doc.version, n) for n in range(doc.chunk_count)]
                if doc
                else []
            )
            chunks = self.index.get_chunks(self.workspace_id, ids)
            self._texts[doc_id] = [(c.chunk_id, normalize_quote(c.content)) for c in chunks]
        return self._texts[doc_id]

    def resolve(self, evidence: GoldEvidence) -> frozenset[str]:
        quote = normalize_quote(evidence.quote)
        chunks = self._chunks(evidence.doc_id)
        exact = frozenset(cid for cid, text in chunks if quote in text)
        if exact:
            return exact
        # cita que cruza el límite entre dos fragmentos: basta con su comienzo o su final
        head, tail = quote[:40], quote[-40:]
        return frozenset(cid for cid, text in chunks if head in text or tail in text)


def evaluate_search(
    index: SearchIndex,
    workspace_id: str,
    items: Sequence[EvalItem],
    k: int = 8,
    mode: Literal["or", "and"] = "or",
) -> SearchEvalReport:
    resolver = GoldResolver(index, workspace_id)
    results: list[ItemResult] = []
    skipped: list[str] = []
    for item in items:
        if item.type == "unanswerable":
            skipped.append(item.id)
            continue
        gold = [(e, resolver.resolve(e)) for e in item.evidence]
        relevant: dict[str, int] = {}
        for evidence, chunk_ids in gold:
            for chunk_id in chunk_ids:
                relevant[chunk_id] = max(relevant.get(chunk_id, 0), evidence.grade)
        started = time.perf_counter()
        hits = index.search(SearchQuery(workspace_id, item.question, max(k, POOL), mode))
        latency = (time.perf_counter() - started) * 1000
        ranking = [h.chunk_id for h in hits]
        sets = [chunk_ids for _, chunk_ids in gold]
        results.append(
            ItemResult(
                id=item.id,
                type=item.type,
                first_rank=first_relevant_rank(ranking, relevant),
                recall={n: recall_at(ranking, sets, n) for n in RECALL_KS},
                precision=precision_at(ranking, relevant, k),
                ndcg=ndcg_at(ranking, relevant, k),
                rr=reciprocal_rank(ranking, relevant),
                latency_ms=latency,
                unresolved_quotes=tuple(e.quote for e, ids in gold if not ids),
                gold_chunks=tuple(tuple(sorted(ids)) for ids in sets),
            )
        )
    return SearchEvalReport(k, mode, tuple(results), tuple(skipped))
