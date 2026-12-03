"""Evaluación de lo que ENTREGA la búsqueda previa del chat (ADR-030), sin LLM.

Reproduce el nodo ``prefetch`` con las mismas funciones (``search_knowledge`` →
``search_summaries`` → ``plan_reads``) y mide si la evidencia de referencia llega como texto íntegro
citable. Es la métrica que importa para un modelo chico: si la evidencia no llega, no puede
responder bien.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from wiki_agentica.application.chat.prefetch import balance, plan_reads
from wiki_agentica.application.chat.query import QueryService
from wiki_agentica.application.use_cases.evaluation import EvalItem, GoldResolver
from wiki_agentica.domain.evaluation import percentile
from wiki_agentica.domain.identifiers import format_chunk_id, parse_chunk_id


@dataclass(frozen=True, slots=True)
class DeliveryItem:
    id: str
    type: str
    delivered: tuple[str, ...]  # fragmentos leídos íntegros (citables)
    gold_delivered: bool  # llegó al menos un fragmento de la evidencia de referencia
    coverage: float  # fracción de citas de referencia con algún fragmento entregado
    summary_doc: str | None  # documento del resumen entregado (None = sin resumen)
    summary_on_target: bool | None  # el resumen es de un documento de la evidencia
    latency_ms: float
    unresolved_quotes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DeliveryReport:
    search_k: int
    reads: int
    items: tuple[DeliveryItem, ...]
    skipped: tuple[str, ...] = field(default=())

    def summary(self) -> dict[str, Any]:
        scored = [i for i in self.items if not i.unresolved_quotes]
        n = len(scored) or 1
        with_summary = [i for i in scored if i.summary_doc is not None]
        by_type: dict[str, list[DeliveryItem]] = {}
        for item in scored:
            by_type.setdefault(item.type, []).append(item)
        return {
            "questions": len(self.items),
            "scored": len(scored),
            "unresolved": [i.id for i in self.items if i.unresolved_quotes],
            "gold_delivered_rate": round(sum(i.gold_delivered for i in scored) / n, 4),
            "evidence_coverage": round(sum(i.coverage for i in scored) / n, 4),
            "summary_rate": round(len(with_summary) / n, 4),
            "summary_on_target": round(
                sum(bool(i.summary_on_target) for i in with_summary) / (len(with_summary) or 1), 4
            ),
            "delivered_chunks_mean": round(sum(len(i.delivered) for i in scored) / n, 2),
            "by_type_gold_delivered": {
                t: round(sum(i.gold_delivered for i in xs) / len(xs), 3)
                for t, xs in sorted(by_type.items())
            },
            "latency_ms_p50": round(percentile([i.latency_ms for i in self.items], 50), 2),
            "latency_ms_p95": round(percentile([i.latency_ms for i in self.items], 95), 2),
        }


def _with_next(chunk_id: str) -> list[str]:
    ref = parse_chunk_id(chunk_id)
    return [chunk_id, format_chunk_id(ref.doc_id, ref.version, ref.ordinal + 1)]


def evaluate_delivery(
    query: QueryService,
    resolver: GoldResolver,
    workspace_id: str,
    items: Sequence[EvalItem],
    *,
    search_k: int = 5,
    reads: int = 2,
) -> DeliveryReport:
    results: list[DeliveryItem] = []
    skipped: list[str] = []
    for item in items:
        if item.type == "unanswerable":
            skipped.append(item.id)
            continue
        gold = [(e, resolver.resolve(e)) for e in item.evidence]
        started = time.perf_counter()
        hits = query.search_knowledge(workspace_id, item.question, search_k)
        ranked = [h["chunk_id"] for h in hits]
        named = query.named_documents(workspace_id, item.question)
        if named:  # igual que el nodo: una búsqueda acotada por documento nombrado
            for doc_id in named:
                scoped = query.search_knowledge(workspace_id, item.question, 3, [doc_id])
                ranked += [h["chunk_id"] for h in scoped]
            ranked = balance(ranked, named)
        pack = query.orientation(workspace_id, item.question)
        summary = pack[0] if pack else None
        to_read, extra = plan_reads(ranked, pack, reads)
        latency = (time.perf_counter() - started) * 1000
        # igual que el nodo: lecturas BM25 con el fragmento siguiente; la del resumen, sola
        wanted = [c for r in to_read for c in _with_next(r)] + extra
        existing = {c.chunk_id for c in query.index.get_chunks(workspace_id, wanted)}
        delivered = tuple(dict.fromkeys(c for c in wanted if c in existing))
        sets = [ids for _e, ids in gold if ids]
        covered = [bool(ids & set(delivered)) for ids in sets]
        gold_docs = {e.doc_id for e in item.evidence}
        summary_doc = str(summary["doc_id"]) if summary else None
        results.append(
            DeliveryItem(
                id=item.id,
                type=item.type,
                delivered=delivered,
                gold_delivered=any(covered),
                coverage=sum(covered) / len(sets) if sets else 0.0,
                summary_doc=summary_doc,
                summary_on_target=(summary_doc in gold_docs) if summary_doc else None,
                latency_ms=latency,
                unresolved_quotes=tuple(e.quote for e, ids in gold if not ids),
            )
        )
    return DeliveryReport(search_k, reads, tuple(results), tuple(skipped))
