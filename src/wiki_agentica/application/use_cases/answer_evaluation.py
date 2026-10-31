"""Evaluación de respuestas del chat (F2-E5b).

Corre cada pregunta por el chat real en modo depuración y cruza la evidencia *gold* (anclada por
cita textual) con lo que ocurrió en la ejecución:

- **recuperado**: el ``chunk_id`` apareció en un resultado de búsqueda (solo extracto);
- **entregado**: su texto íntegro llegó al LLM (``read_passage`` / ``get_section``);
- **omitido**: una lectura lo dejó fuera por el presupuesto de contexto;
- **citado**: la respuesta lo cita y la cita está verificada.

Con un juez LLM opcional se mide además la cobertura de ``answer_points``. Cada pregunta se
clasifica con la taxonomía de FASE2: A (recuperación), B (parada prematura), C (síntesis),
D (contexto recortado), E (falla del proveedor) y ``abstention`` (no se abstuvo en una pregunta
sin respuesta).
"""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage

from wiki_agentica.application.chat.service import ChatService
from wiki_agentica.application.use_cases.evaluation import EvalItem, GoldResolver
from wiki_agentica.domain.evaluation import percentile
from wiki_agentica.domain.identifiers import find_chunk_ids

Outcome = Literal["ok", "partial", "fail"]
READ_TOOLS = ("read_passage", "get_section")
LLM_DOWN_PREFIX = "el LLM no respondió"
FULL_COVERAGE = 0.999

JUDGE_PROMPT = """Eres un evaluador estricto de respuestas. No uses conocimiento propio.

Pregunta: {question}

Respuesta a evaluar:
<<<
{answer}
>>>

Puntos que una respuesta completa debe contener:
{points}

Para cada punto decide:
- "covered": la respuesta lo afirma (aunque sea con otras palabras);
- "partial": lo menciona de forma incompleta o ambigua;
- "missing": no lo menciona o lo contradice.

Responde SOLO con JSON, sin texto adicional:
{{"points": [{{"n": 1, "verdict": "covered"}}, ...]}}"""

_VERDICT_SCORE = {"covered": 1.0, "partial": 0.5, "missing": 0.0}
_JSON_RE = re.compile(r"\{.*\}", re.DOTALL)


class AnswerJudge:
    """LLM juez con salida JSON. Si no se puede interpretar, la cobertura queda en ``None``."""

    def __init__(self, model: BaseChatModel) -> None:
        self.model = model

    async def grade(self, question: str, answer: str, points: Sequence[str]) -> list[str] | None:
        listed = "\n".join(f"{n}. {p}" for n, p in enumerate(points, 1))
        prompt = JUDGE_PROMPT.format(question=question, answer=answer, points=listed)
        response = await self.model.ainvoke([HumanMessage(prompt)])
        text = response.text if isinstance(response.text, str) else str(response.content)
        match = _JSON_RE.search(text)
        if not match:
            return None
        try:
            raw = json.loads(match.group(0))["points"]
            verdicts = {int(p["n"]): str(p["verdict"]).lower() for p in raw}
        except (ValueError, KeyError, TypeError):
            return None
        out = [verdicts.get(n, "missing") for n in range(1, len(points) + 1)]
        return [v if v in _VERDICT_SCORE else "missing" for v in out]


@dataclass(frozen=True, slots=True)
class RunEvidence:
    """Qué fragmentos aparecieron en la ejecución, según los eventos de depuración."""

    retrieved: frozenset[str]
    delivered: frozenset[str]
    omitted: frozenset[str]
    tool_calls: tuple[str, ...]
    llm_calls: int
    input_tokens: int


def collect_evidence(events: Sequence[dict[str, Any]]) -> RunEvidence:
    retrieved: set[str] = set()
    delivered: set[str] = set()
    omitted: set[str] = set()
    tools: list[str] = []
    llm_calls = tokens = 0
    for event in events:
        kind = event.get("type")
        if kind == "debug_llm_input":
            llm_calls += 1
            tokens += int(event.get("est_tokens", 0))
        if kind != "debug_tool_result":
            continue
        tools.append(str(event["name"]))
        omitted.update(event.get("dropped_chunk_ids") or ())
        content = str(event.get("content", ""))
        if event["name"] in READ_TOOLS:
            try:
                parsed = json.loads(content)
            except ValueError:  # resultado recortado a texto: solo se sabe que aparecieron
                retrieved.update(find_chunk_ids(content))
                continue
            delivered.update(c["chunk_id"] for c in parsed.get("chunks", []) if "chunk_id" in c)
            omitted.update(parsed.get("omitted_chunk_ids", []))
        else:
            retrieved.update(find_chunk_ids(content))
    return RunEvidence(
        frozenset(retrieved),
        frozenset(delivered),
        frozenset(omitted - delivered),
        tuple(tools),
        llm_calls,
        tokens,
    )


@dataclass(frozen=True, slots=True)
class AnswerItemResult:
    id: str
    type: str
    outcome: Outcome
    failure: str | None  # A | B | C | D | E | abstention
    gold: tuple[str, ...]
    retrieved_gold: tuple[str, ...]
    delivered_gold: tuple[str, ...]
    omitted_gold: tuple[str, ...]
    cited_gold: tuple[str, ...]
    cited: tuple[str, ...]
    unsupported: tuple[str, ...]
    abstained: bool
    coverage: float | None
    verdicts: tuple[str, ...] | None
    tool_calls: tuple[str, ...]
    llm_calls: int
    input_tokens: int
    seconds: float
    answer: str
    warnings: tuple[str, ...]
    trace_file: str | None = None


def classify(
    item: EvalItem,
    gold: frozenset[str],
    run: RunEvidence,
    cited: frozenset[str],
    abstained: bool,
    coverage: float | None,
    llm_down: bool,
) -> tuple[Outcome, str | None]:
    if item.type == "unanswerable":
        if llm_down:
            return "fail", "E"
        return ("ok", None) if abstained else ("fail", "abstention")
    if llm_down:
        return "fail", "E"
    cited_gold = gold & cited
    complete = coverage is None or coverage >= FULL_COVERAGE
    if cited_gold and complete and not abstained:
        return "ok", None
    if gold & run.delivered:
        failure = "C"  # tuvo el texto íntegro y aun así respondió incompleto
    elif gold & run.omitted:
        failure = "D"
    elif gold & run.retrieved:
        failure = "B"  # vio el extracto pero no leyó el texto íntegro
    else:
        failure = "A"
    partial = bool(cited_gold) or bool(coverage and coverage > 0)
    return ("partial" if partial and not abstained else "fail"), failure


@dataclass(frozen=True, slots=True)
class AnswerEvalReport:
    items: tuple[AnswerItemResult, ...]
    config: dict[str, Any] = field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        answerable = [i for i in self.items if i.type != "unanswerable"]
        unanswerable = [i for i in self.items if i.type == "unanswerable"]
        judged = [i.coverage for i in answerable if i.coverage is not None]
        cited = sum(len(i.cited) for i in self.items)
        unsupported = sum(len(i.unsupported) for i in self.items)
        seconds = [i.seconds for i in self.items]

        def rate(part: int, whole: int) -> float | None:
            return round(part / whole, 4) if whole else None

        n = len(self.items) or 1
        abstained_ok = sum(1 for i in unanswerable if i.abstained)
        false_abstentions = sum(1 for i in answerable if i.abstained)
        return {
            "questions": len(self.items),
            "outcomes": dict(Counter(i.outcome for i in self.items)),
            "failures": dict(Counter(i.failure for i in self.items if i.failure)),
            "answer_coverage_mean": round(sum(judged) / len(judged), 4) if judged else None,
            "judged": len(judged),
            "gold_cited_rate": rate(sum(1 for i in answerable if i.cited_gold), len(answerable)),
            "gold_delivered_rate": rate(
                sum(1 for i in answerable if i.delivered_gold), len(answerable)
            ),
            "unsupported_citation_rate": rate(unsupported, cited + unsupported),
            "abstention_accuracy": rate(abstained_ok, len(unanswerable)),
            "false_abstention_rate": rate(false_abstentions, len(answerable)),
            "llm_failures": sum(1 for i in self.items if i.failure == "E"),
            "tool_calls_mean": round(sum(len(i.tool_calls) for i in self.items) / n, 2),
            "input_tokens_mean": round(sum(i.input_tokens for i in self.items) / n),
            "seconds_p50": round(percentile(seconds, 50), 1),
            "seconds_p95": round(percentile(seconds, 95), 1),
        }


async def evaluate_answers(
    chat: ChatService,
    resolver: GoldResolver,
    workspace_id: str,
    items: Sequence[EvalItem],
    judge: AnswerJudge | None = None,
    thread_prefix: str = "EVAL",
) -> AnswerEvalReport:
    results: list[AnswerItemResult] = []
    for item in items:
        gold = frozenset(c for e in item.evidence for c in resolver.resolve(e))
        started = time.monotonic()
        thread_id = f"{thread_prefix}-{item.id}"
        events = [e async for e in chat.stream(workspace_id, thread_id, item.question, debug=True)]
        seconds = time.monotonic() - started
        final: dict[str, Any] = next((e for e in reversed(events) if e.get("type") == "final"), {})
        run = collect_evidence(events)
        answer = str(final.get("answer") or "")
        warnings = tuple(str(w) for w in final.get("warnings") or ())
        cited = frozenset(c["chunk_id"] for c in final.get("citations") or ())
        abstained = bool(final.get("evidence_insufficient"))
        llm_down = any(w.startswith(LLM_DOWN_PREFIX) for w in warnings)
        verdicts: list[str] | None = None
        if judge and item.answer_points and item.type != "unanswerable" and not llm_down:
            verdicts = await judge.grade(item.question, answer, item.answer_points)
        coverage = sum(_VERDICT_SCORE[v] for v in verdicts) / len(verdicts) if verdicts else None
        outcome, failure = classify(item, gold, run, cited, abstained, coverage, llm_down)
        results.append(
            AnswerItemResult(
                id=item.id,
                type=item.type,
                outcome=outcome,
                failure=failure,
                gold=tuple(sorted(gold)),
                retrieved_gold=tuple(sorted(gold & run.retrieved)),
                delivered_gold=tuple(sorted(gold & run.delivered)),
                omitted_gold=tuple(sorted(gold & run.omitted)),
                cited_gold=tuple(sorted(gold & cited)),
                cited=tuple(sorted(cited)),
                unsupported=tuple(final.get("unsupported_citations") or ()),
                abstained=abstained,
                coverage=round(coverage, 4) if coverage is not None else None,
                verdicts=tuple(verdicts) if verdicts else None,
                tool_calls=run.tool_calls,
                llm_calls=run.llm_calls,
                input_tokens=run.input_tokens,
                seconds=round(seconds, 2),
                answer=answer,
                warnings=warnings,
                trace_file=final.get("trace_file"),
            )
        )
    return AnswerEvalReport(tuple(results))
