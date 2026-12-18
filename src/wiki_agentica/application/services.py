"""Fachada de aplicación que usan los adaptadores de entrada (CLI, HTTP, MCP)."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from langchain_core.language_models import BaseChatModel

from wiki_agentica.application.chat.query import QueryService, SearchFilters
from wiki_agentica.application.chat.service import ChatService
from wiki_agentica.application.ingestion.deps import IngestionDeps
from wiki_agentica.application.ingestion.runner import IngestionRunner, RunOutcome
from wiki_agentica.application.ports import (
    IdGenerator,
    SearchIndex,
    SearchQuery,
    SummaryIndex,
    WorkspaceRepository,
)
from wiki_agentica.application.ports.search import IndexedDocument
from wiki_agentica.application.ports.telemetry import TraceReader
from wiki_agentica.application.projects import ProjectService
from wiki_agentica.application.use_cases.answer_evaluation import (
    AnswerEvalReport,
    AnswerJudge,
    evaluate_answers,
)
from wiki_agentica.application.use_cases.corpus import (
    CorpusReport,
    reindex_workspace,
    validate_corpus,
)
from wiki_agentica.application.use_cases.delivery_evaluation import (
    DeliveryReport,
    evaluate_delivery,
)
from wiki_agentica.application.use_cases.edits import EDIT_JOB_KIND, EditScan, scan_edits
from wiki_agentica.application.use_cases.evaluation import (
    GoldResolver,
    SearchEvalReport,
    evaluate_search,
    parse_dataset,
)
from wiki_agentica.application.use_cases.relations import rebuild_relations
from wiki_agentica.application.use_cases.summaries import (
    Progress,
    SummaryConfig,
    index_stored_summaries,
    pending_summaries,
    summarize_document,
)
from wiki_agentica.application.use_cases.vault import VaultReport, refresh_vault
from wiki_agentica.domain.errors import DomainError, NotFoundError
from wiki_agentica.domain.models import Document, IngestionJob, JobEvent, SearchHit, Section
from wiki_agentica.domain.states import (
    DEFAULT_CLASSIFICATION,
    Classification,
    JobState,
    ReviewDecision,
)
from wiki_agentica.domain.summaries import DocumentSummaries


class FileTooLargeError(DomainError):
    pass


class UnsupportedFormatError(DomainError):
    pass


@dataclass(frozen=True, slots=True)
class KnownSource:
    """Un original ya conocido por su hash: publicado, en curso/revisión o en cuarentena."""

    status: Literal["published", "in_progress", "quarantined"]
    doc_id: str | None
    job_id: str | None = None


@dataclass(frozen=True, slots=True)
class SyncReport:
    scan: EditScan
    enqueued: tuple[str, ...] = ()


@dataclass
class WikiApp:
    deps: IngestionDeps
    runner: IngestionRunner
    ids: IdGenerator
    workspaces: WorkspaceRepository
    chat: ChatService
    llm_configured: bool = False
    # Configuración de recuperación vigente (pesos BM25, tamaño de fragmento…) para registrar
    # junto a cada corrida de evaluación.
    retrieval_config: dict[str, Any] = field(default_factory=dict)
    chat_config: dict[str, Any] = field(default_factory=dict)  # proveedor, modelo, límites
    judge_model: BaseChatModel | None = None  # juez de la evaluación de respuestas (F2-E5b)
    query: QueryService | None = None  # casos de uso de consulta (herramientas del chat y MCP)
    traces: TraceReader | None = None  # telemetría local (F2-E2): `wiki trace`, GET /runs
    # Índice del camino de consulta (con rerank si está activo, ADR-028); None = deps.index
    search_index: SearchIndex | None = None
    # Resúmenes generados (ADR-030): capa del índice y modelo que los genera (None = desactivado)
    summary_index: SummaryIndex | None = None
    summary_model: BaseChatModel | None = None
    summary_config: SummaryConfig | None = None
    # Clasificaciones que no se envían al LLM (proveedor en la nube, ADR-033)
    withheld: frozenset[Classification] = frozenset()
    projects: ProjectService | None = None  # proyectos, políticas y notas (ADR-038)

    def _is_withheld(self, workspace_id: str, doc_id: str) -> bool:
        meta = self.deps.metadata.read(workspace_id, doc_id) or {}
        value = meta.get("access", {}).get("classification", DEFAULT_CLASSIFICATION.value)
        return value in {c.value for c in self.withheld}

    @property
    def summaries_enabled(self) -> bool:
        return (
            self.summary_index is not None
            and self.summary_model is not None
            and self.summary_config is not None
        )

    def pending_summaries(self, workspace_id: str) -> list[str]:
        pending = pending_summaries(workspace_id, self.deps.metadata, self.deps.corpus)
        return [d for d in pending if not self._is_withheld(workspace_id, d)]

    async def summarize(
        self,
        workspace_id: str,
        doc_id: str,
        *,
        progress: Progress | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> DocumentSummaries:
        """Genera e indexa los resúmenes de un documento publicado (lento: usa el LLM)."""
        if not self.summaries_enabled:
            raise DomainError("resúmenes desactivados: defina WIKI_SUMMARY_MODEL")
        assert self.summary_index and self.summary_model and self.summary_config
        if self._is_withheld(workspace_id, doc_id):
            raise DomainError(
                f"{doc_id} es confidencial y el LLM es de la nube: no se le envía (ADR-033)"
            )
        try:
            return await summarize_document(
                workspace_id,
                doc_id,
                metadata=self.deps.metadata,
                corpus=self.deps.corpus,
                index=self.deps.index,
                summaries=self.summary_index,
                model=self.summary_model,
                clock=self.deps.clock,
                config=self.summary_config,
                progress=progress,
                should_stop=should_stop,
            )
        except ValueError as exc:
            raise DomainError(str(exc)) from exc

    @property
    def query_index(self) -> SearchIndex:
        return self.search_index or self.deps.index

    def workspace_exists(self, workspace_id: str) -> bool:
        return self.workspaces.get(workspace_id) is not None

    # -------------------------------------------------------------- ingesta

    async def submit(
        self,
        workspace_id: str,
        filename: str,
        data: bytes,
        *,
        expect_sha256: str | None = None,
        replaces_doc_id: str | None = None,
        classification: str | None = None,
    ) -> IngestionJob:
        """Guarda el archivo en staging y crea el trabajo en ``RECEIVED`` (cola persistida)."""
        if classification is not None and classification not in Classification:
            allowed = ", ".join(c.value for c in Classification)
            raise DomainError(f"clasificación no válida: {classification!r} (use {allowed})")
        if len(data) > self.deps.config.format_policy.max_size_bytes:
            raise FileTooLargeError("El archivo supera el tamaño máximo permitido.")
        job_id = self.ids.new_job_id()
        staged = self.deps.corpus.stage_upload(workspace_id, job_id, filename, data)
        detected = self.deps.detector.detect(self.deps.corpus.resolve(staged), name_hint=filename)
        reason = self.deps.config.format_policy.rejection_reason(
            detected.format if detected else None, len(data)
        )
        if reason:  # rechazo inmediato y claro (HTTP 415), sin crear trabajo
            self.deps.corpus.discard_staging(workspace_id, job_id)
            raise UnsupportedFormatError(reason)
        now = self.deps.clock.now()
        job = IngestionJob(
            job_id=job_id,
            workspace_id=workspace_id,
            state=JobState.RECEIVED,
            created_at=now,
            updated_at=now,
            original_name=filename,
            staging_path=staged,
            expect_sha256=expect_sha256,
            replaces_doc_id=replaces_doc_id,
            classification=classification,
        )
        self.deps.jobs.add(job)
        event = JobEvent(
            job_id, now, JobState.RECEIVED, f"Recibido: {filename}", {"bytes": len(data)}
        )
        self.deps.jobs.append_event(event)
        await self.deps.events.publish(event)
        return job

    def known_source(self, workspace_id: str, sha256: str) -> KnownSource | None:
        """Consulta previa por hash (ingesta por lotes): evita copiar y convertir de nuevo."""
        version = self.deps.documents.find_by_sha256(workspace_id, sha256)
        if version is not None:
            return KnownSource("published", version.doc_id)
        for job in self.deps.jobs.find_by_sha256(workspace_id, sha256):
            if not job.state.is_terminal:
                return KnownSource("in_progress", job.doc_id, job.job_id)
            if job.state is JobState.QUARANTINED:
                return KnownSource("quarantined", job.doc_id, job.job_id)
        return None

    async def run_job(self, job_id: str) -> RunOutcome:
        return await self.runner.run(job_id)

    async def resume_job(self, job_id: str) -> RunOutcome:
        return await self.runner.resume(job_id)

    async def review(
        self, job_id: str, decision: ReviewDecision, reviewer: str, notes: str = ""
    ) -> RunOutcome:
        return await self.runner.review(job_id, decision, reviewer, notes)

    async def retry(self, job_id: str) -> RunOutcome:
        job = self.job(job_id)
        if job.state is not JobState.FAILED:
            raise DomainError(f"{job_id} no está en FAILED (estado: {job.state.value})")
        limit = self.deps.config.max_manual_retries
        if job.attempts >= limit:
            raise DomainError(
                f"{job_id} ya se reintentó {job.attempts} veces (límite {limit}): "
                "revise el error y vuelva a subir el archivo."
            )
        return await self.runner.run(job_id)

    # -------------------------------------------------------------- consultas

    def job(self, job_id: str) -> IngestionJob:
        job = self.deps.jobs.get(job_id)
        if job is None:
            raise NotFoundError(f"No existe el trabajo {job_id}")
        return job

    def validation_report(self, job_id: str) -> dict[str, Any] | None:
        job = self.job(job_id)
        if job.doc_id is None:
            return None
        path = f"workspaces/{job.workspace_id}/reports/{job.doc_id}/{job_id}.validation.json"
        if not self.deps.corpus.exists(path):
            return None
        data = json.loads(self.deps.corpus.read_text(path))
        return data if isinstance(data, dict) else None

    def review_material(self, job_id: str) -> tuple[str, Path, str]:
        """``(Markdown canónico, ruta del original, nombre)`` de un trabajo en revisión."""
        job = self.job(job_id)
        canonical = f"workspaces/{job.workspace_id}/staging/{job_id}/canonical.md"
        if not self.deps.corpus.exists(canonical) or not self.deps.corpus.exists(job.staging_path):
            raise NotFoundError(f"{job_id} no tiene material de revisión disponible")
        markdown = self.deps.corpus.read_text(canonical)
        return markdown, self.deps.corpus.resolve(job.staging_path), job.original_name

    def documents(self, workspace_id: str) -> list[Document]:
        return self.deps.documents.list_by_workspace(workspace_id)

    def document(self, doc_id: str) -> Document:
        doc = self.deps.documents.get(doc_id)
        if doc is None:
            raise NotFoundError(f"No existe el documento {doc_id}")
        return doc

    def document_metadata(self, doc_id: str) -> dict[str, Any]:
        doc = self.document(doc_id)
        meta = self.deps.metadata.read(doc.workspace_id, doc_id)
        if meta is None:
            raise NotFoundError(f"{doc_id} no tiene metadatos publicados")
        return meta

    def document_markdown(self, doc_id: str) -> str:
        return self.deps.corpus.read_body(self.document_metadata(doc_id)["content"]["file"])

    def document_source(self, doc_id: str) -> tuple[Path, str, str]:
        """``(ruta absoluta, mime, nombre original)`` del original."""
        source = self.document_metadata(doc_id)["source"]
        path = self.deps.corpus.resolve(source["file"])
        return path, source["mime"], source["original_name"]

    def section(self, doc_id: str, section_id: str) -> Section:
        doc = self.document(doc_id)
        found = self.deps.index.get_section(doc.workspace_id, doc_id, section_id)
        if found is None:
            raise NotFoundError(f"No existe la sección {section_id} en {doc_id}")
        return found

    def indexed_documents(self, workspace_id: str) -> list[IndexedDocument]:
        return self.deps.index.list_documents(workspace_id)

    def jobs(self, workspace_id: str, limit: int = 20) -> list[IngestionJob]:
        return self.deps.jobs.list_by_workspace(workspace_id, limit)

    def events(self, job_id: str) -> list[JobEvent]:
        return self.deps.jobs.list_events(job_id)

    def search(
        self,
        workspace_id: str,
        text: str,
        top_k: int = 8,
        mode: Literal["or", "and"] = "or",
        filters: SearchFilters | None = None,
    ) -> list[SearchHit]:
        f = filters or SearchFilters()
        return self.query_index.search(
            SearchQuery(
                workspace_id,
                text,
                top_k,
                mode,
                formats=f.formats,
                classifications=f.classifications,
                published_after=f.published_after,
                published_before=f.published_before,
            )
        )

    def evaluate_search(
        self,
        workspace_id: str,
        dataset: list[dict[str, Any]],
        k: int = 8,
        mode: Literal["or", "and"] = "or",
    ) -> SearchEvalReport:
        """Línea base de búsqueda (F2-E5a) sobre un dataset con evidencia anclada por cita."""
        return evaluate_search(self.query_index, workspace_id, parse_dataset(dataset), k, mode)

    def evaluate_delivery(self, workspace_id: str, dataset: list[dict[str, Any]]) -> DeliveryReport:
        """Qué evidencia citable entrega la búsqueda previa del chat (ADR-030), sin LLM."""
        if self.query is None:
            raise DomainError("servicio de consulta no disponible")
        return evaluate_delivery(
            self.query,
            GoldResolver(self.deps.index, workspace_id),
            workspace_id,
            parse_dataset(dataset),
            reads=int(self.chat_config.get("prefetch_read", 2)),
        )

    async def evaluate_answers(
        self,
        workspace_id: str,
        dataset: list[dict[str, Any]],
        *,
        only: set[str] | None = None,
        judge: bool = True,
        thread_prefix: str = "EVAL",
    ) -> AnswerEvalReport:
        """Evaluación de respuestas (F2-E5b): corre el chat real y clasifica A/B/C/D/E."""
        items = [i for i in parse_dataset(dataset) if not only or i.id in only]
        grader = AnswerJudge(self.judge_model) if judge and self.judge_model else None
        resolver = GoldResolver(self.deps.index, workspace_id)
        return await evaluate_answers(
            self.chat, resolver, workspace_id, items, grader, thread_prefix
        )

    # -------------------------------------------------------------- corpus

    def validate_corpus(self, workspace_id: str) -> CorpusReport:
        return validate_corpus(workspace_id, self.deps.metadata, self.deps.corpus)

    async def sync_edits(self, workspace_id: str) -> SyncReport:
        """Detecta ediciones manuales del cuerpo en la bóveda y encola un trabajo por cada una
        (F2-E4). El trabajo usa una copia del original en staging: el original nunca se mueve."""
        scan = scan_edits(workspace_id, self.deps.corpus, self.deps.metadata, self.deps.jobs)
        enqueued: list[str] = []
        for candidate in scan.candidates:
            job_id = self.ids.new_job_id()
            original = self.deps.corpus.resolve(candidate.source_path).read_bytes()
            staged = self.deps.corpus.stage_upload(
                workspace_id, job_id, candidate.original_name, original
            )
            now = self.deps.clock.now()
            job = IngestionJob(
                job_id=job_id,
                workspace_id=workspace_id,
                state=JobState.RECEIVED,
                created_at=now,
                updated_at=now,
                original_name=candidate.original_name,
                staging_path=staged,
                doc_id=candidate.doc_id,
                replaces_doc_id=candidate.doc_id,
                expect_sha256=candidate.body_sha256,
                kind=EDIT_JOB_KIND,
            )
            self.deps.jobs.add(job)
            event = JobEvent(
                job_id,
                now,
                JobState.RECEIVED,
                f"Edición manual detectada en {candidate.doc_id}",
                {"doc_id": candidate.doc_id, "body_sha256": candidate.body_sha256},
            )
            self.deps.jobs.append_event(event)
            await self.deps.events.publish(event)
            enqueued.append(job_id)
        return SyncReport(scan, tuple(enqueued))

    def refresh_vault(self, workspace_id: str) -> VaultReport:
        """Regenera la bóveda Obsidian (front matter, bloques ``wiki:*`` e ``index.md``)."""
        return refresh_vault(
            workspace_id, self.deps.corpus, self.deps.metadata, self.deps.relations
        )

    def reindex(self, workspace_id: str, *, relations_only: bool = False) -> tuple[int, int]:
        """Reconstruye el índice (salvo ``relations_only``) y después recalcula las relaciones de
        todos los documentos con el índice completo. Devuelve (reindexados, con relaciones)."""
        count = 0
        if not relations_only:
            count = reindex_workspace(
                workspace_id,
                self.deps.metadata,
                self.deps.corpus,
                self.deps.index,
                max_chars=self.deps.config.chunk_max_chars,
            )
        related = rebuild_relations(
            workspace_id,
            self.deps.metadata,
            self.deps.corpus,
            self.deps.index,
            self.deps.relations,
        )
        if self.summary_index is not None and not relations_only:
            # publish() borró los resúmenes: se reponen desde sus artefactos, sin LLM (ADR-030)
            index_stored_summaries(
                workspace_id, self.deps.metadata, self.deps.corpus, self.summary_index
            )
        return count, related
