"""Ejecución del grafo de ingesta para un trabajo (``thread_id = job_id``).

* ``run``: primera ejecución o reintento (empieza en ``START``; los nodos son idempotentes).
* ``resume``: continúa un hilo interrumpido por caída del proceso desde su último checkpoint.
* ``review``: reanuda un ``interrupt`` de revisión con ``Command(resume=...)``.
Cualquier excepción no recuperada deja el trabajo en ``FAILED`` (reintentable).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from wiki_agentica.application import telemetry
from wiki_agentica.application.ingestion.deps import IngestionDeps
from wiki_agentica.application.ingestion.state import IngestionState
from wiki_agentica.domain.errors import DomainError
from wiki_agentica.domain.models import JobEvent
from wiki_agentica.domain.states import JobState, ReviewDecision

Graph = CompiledStateGraph[IngestionState, None, IngestionState, IngestionState]


@dataclass(frozen=True, slots=True)
class RunOutcome:
    job_id: str
    state: JobState
    interrupted: bool
    error: str | None = None


class IngestionRunner:
    def __init__(self, graph: Graph, deps: IngestionDeps) -> None:
        self.graph = graph
        self.deps = deps

    @staticmethod
    def _config(job_id: str) -> RunnableConfig:
        return {"configurable": {"thread_id": job_id}}

    async def run(self, job_id: str) -> RunOutcome:
        job = self.deps.jobs.get(job_id)
        if job is None:
            raise DomainError(f"trabajo inexistente: {job_id}")
        if job.state is JobState.FAILED:
            job = job.transition_to(JobState.RECEIVED, self.deps.clock.now())
            self.deps.jobs.update(job)
        initial: IngestionState = {
            "job_id": job.job_id,
            "workspace_id": job.workspace_id,
            "staging_path": job.staging_path,
            "original_name": job.original_name,
            "replaces_doc_id": job.replaces_doc_id,
            "expect_sha256": job.expect_sha256,
            "kind": job.kind,
            "requested_classification": job.classification,
            "review": None,
        }
        return await self._invoke(job_id, initial)

    async def resume(self, job_id: str) -> RunOutcome:
        """Tras una caída: continúa desde el último checkpoint si lo hay."""
        snapshot = await self.graph.aget_state(self._config(job_id))
        if not snapshot.next:
            return await self.run(job_id)
        if snapshot.interrupts:
            return self._outcome(job_id, interrupted=True)
        return await self._invoke(job_id, None)

    async def review(
        self, job_id: str, decision: ReviewDecision, reviewer: str, notes: str = ""
    ) -> RunOutcome:
        job = self.deps.jobs.get(job_id)
        if job is None or job.state is not JobState.NEEDS_REVIEW:
            raise DomainError(f"{job_id} no está pendiente de revisión")
        answer = {"decision": decision.value, "reviewer": reviewer, "notes": notes}
        command: Command[str] = Command(resume=answer)
        return await self._invoke(job_id, command)

    async def _invoke(self, job_id: str, payload: Any) -> RunOutcome:
        job = self.deps.jobs.get(job_id)
        with (
            telemetry.bind(
                run_id=telemetry.new_run_id(),
                job_id=job_id,
                workspace_id=job.workspace_id if job else None,
                doc_id=job.doc_id if job else None,
            ),
            telemetry.span(
                "graph.run",
                component="graph.ingestion",
                graph="ingestion",
                kind=job.kind if job else None,
            ) as span,
        ):
            try:
                result = await self.graph.ainvoke(payload, self._config(job_id))
            except Exception as exc:  # cualquier fallo no recuperado → FAILED reintentable
                span.fail(exc)
                await self._fail(job_id, exc)
                return self._outcome(job_id, error=str(exc))
            outcome = self._outcome(job_id, interrupted=bool(result.get("__interrupt__")))
            span.set(outcome=outcome.state.value, interrupted=outcome.interrupted)
            return outcome

    async def _fail(self, job_id: str, exc: Exception) -> None:
        job = self.deps.jobs.get(job_id)
        if job is None or job.state.is_terminal:
            return
        message = f"{type(exc).__name__}: {exc}"
        now = self.deps.clock.now()
        if job.state is not JobState.NEEDS_REVIEW:
            # FAILED es alcanzable desde cualquier estado de proceso (ADR-014): se fuerza aquí
            # porque el fallo puede ocurrir en nodos sin transición propia a FAILED.
            from dataclasses import replace

            self.deps.jobs.update(
                replace(job, state=JobState.FAILED, updated_at=now, error=message)
            )
        event = JobEvent(job_id, now, JobState.FAILED, f"Error: {message}", {"error": message})
        self.deps.jobs.append_event(event)
        await self.deps.events.publish(event)

    def _outcome(
        self, job_id: str, *, interrupted: bool = False, error: str | None = None
    ) -> RunOutcome:
        job = self.deps.jobs.get(job_id)
        assert job is not None
        return RunOutcome(job_id, job.state, interrupted, error or job.error)
