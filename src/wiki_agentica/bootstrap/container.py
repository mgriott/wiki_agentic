"""Composición de dependencias: el único lugar que conoce todos los adaptadores."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from functools import partial
from typing import Any

import structlog
from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from wiki_agentica.adapters.inbound.http.context import HttpContext
from wiki_agentica.adapters.outbound.docling_serve.client import DoclingServeConverter
from wiki_agentica.adapters.outbound.docling_serve.diagnostics import check_docling
from wiki_agentica.adapters.outbound.embeddings.diagnostics import check_embedder, check_vectors
from wiki_agentica.adapters.outbound.embeddings.ollama_embedder import OllamaEmbedder
from wiki_agentica.adapters.outbound.embeddings.onnx_embedder import OnnxEmbedder
from wiki_agentica.adapters.outbound.events.bus import InProcessEventBus
from wiki_agentica.adapters.outbound.extractors.diagnostics import check_poppler
from wiki_agentica.adapters.outbound.extractors.reference import CompositeReferenceExtractor
from wiki_agentica.adapters.outbound.filesystem.corpus import FilesystemCorpusStore
from wiki_agentica.adapters.outbound.filesystem.layout import check_data_dir, ensure_data_layout
from wiki_agentica.adapters.outbound.filesystem.metadata import YamlMetadataStore
from wiki_agentica.adapters.outbound.formats.signature_detector import SignatureFormatDetector
from wiki_agentica.adapters.outbound.llm.diagnostics import check_llm
from wiki_agentica.adapters.outbound.llm.provider import (
    InitChatModelProvider,
    LlmConfigurationError,
)
from wiki_agentica.adapters.outbound.native.converter import NativeTextConverter, RoutingConverter
from wiki_agentica.adapters.outbound.rerank.diagnostics import check_reranker
from wiki_agentica.adapters.outbound.rerank.onnx_cross_encoder import OnnxCrossEncoder
from wiki_agentica.adapters.outbound.sqlite import fts_index, registry
from wiki_agentica.adapters.outbound.sqlite.connection import Database
from wiki_agentica.adapters.outbound.sqlite.diagnostics import check_sqlite_fts5
from wiki_agentica.adapters.outbound.sqlite.projects import SqliteProjectStore
from wiki_agentica.adapters.outbound.sqlite.relations import SqliteRelationStore
from wiki_agentica.adapters.outbound.system.clock import SystemClock, UlidGenerator
from wiki_agentica.adapters.outbound.telemetry.sqlite_store import SqliteTelemetryStore
from wiki_agentica.adapters.outbound.text.stemming import build_expander
from wiki_agentica.adapters.outbound.traces.jsonl import JsonlTraceStore
from wiki_agentica.application import telemetry
from wiki_agentica.application.chat.graph import build_chat_graph
from wiki_agentica.application.chat.nodes import ChatDeps
from wiki_agentica.application.chat.query import QueryService
from wiki_agentica.application.chat.service import ChatService
from wiki_agentica.application.diagnostics import CheckResult, HealthCheck, run_checks
from wiki_agentica.application.ingestion.config import IngestionConfig
from wiki_agentica.application.ingestion.deps import IngestionDeps
from wiki_agentica.application.ingestion.graph import build_ingestion_graph
from wiki_agentica.application.ingestion.runner import IngestionRunner
from wiki_agentica.application.ports import (
    Clock,
    ConversionOptions,
    DocumentConverter,
    Embedder,
    IdGenerator,
    Reranker,
    SearchIndex,
    VectorSearch,
)
from wiki_agentica.application.ports.telemetry import NullTelemetry
from wiki_agentica.application.projects import ProjectService
from wiki_agentica.application.services import WikiApp
from wiki_agentica.application.use_cases.hybrid import HybridSearchIndex
from wiki_agentica.application.use_cases.rerank import RerankingSearchIndex
from wiki_agentica.application.use_cases.summaries import SummaryConfig
from wiki_agentica.bootstrap.settings import Settings
from wiki_agentica.domain.fidelity import FidelityThresholds
from wiki_agentica.domain.models import Workspace
from wiki_agentica.domain.policies import FormatPolicy, PublicationPolicy
from wiki_agentica.domain.states import WITHHELD_FROM_CLOUD, Classification

log = structlog.get_logger(__name__)


# Proveedores que no son del usuario: ahí no se envían documentos confidenciales (ADR-033).
CLOUD_PROVIDERS = frozenset({"groq", "anthropic", "openai", "azure_openai"})


@dataclass
class Container:
    settings: Settings
    clock: Clock = field(default_factory=SystemClock)
    ids: IdGenerator = field(default_factory=UlidGenerator)
    events: InProcessEventBus = field(default_factory=InProcessEventBus)
    _reranker: Reranker | None = field(default=None, init=False, repr=False)
    _embedder: Embedder | None = field(default=None, init=False, repr=False)

    # -------------------------------------------------------------- piezas

    def docling_converter(self) -> DocumentConverter:
        s = self.settings
        return DoclingServeConverter(
            s.docling_url,
            self.clock,
            api_key=s.docling_api_key.get_secret_value() if s.docling_api_key else None,
            timeout_s=s.docling_timeout_s,
            poll_interval_s=s.docling_poll_interval_s,
        )

    def converter(self) -> DocumentConverter:
        # MD/TXT (y CSV si se configura) no pasan por Docling (ADR-026)
        return RoutingConverter.with_native(
            self.docling_converter(), NativeTextConverter(self.clock), self.settings.native_formats
        )

    def ingestion_config(self) -> IngestionConfig:
        s = self.settings
        return IngestionConfig(
            format_policy=FormatPolicy.of(s.supported_formats, s.max_upload_bytes),
            publication_policy=PublicationPolicy(s.publication_policy),
            fidelity=FidelityThresholds(
                token=s.fidelity_token_threshold, numeric=s.fidelity_numeric_threshold
            ),
            conversion=ConversionOptions(do_pdf_heading_hierarchy=s.docling_heading_hierarchy),
            chunk_max_chars=s.chunk_max_chars,
            convert_max_attempts=s.docling_max_attempts,
            max_manual_retries=s.max_manual_retries,
            default_classification=s.default_classification,
        )

    def chat_model(self) -> BaseChatModel | None:
        """Modelo del chat o ``None`` (modo solo recuperación) si no hay LLM utilizable."""
        s = self.settings
        provider = InitChatModelProvider(
            s.llm_provider,
            s.llm_model_effective,
            base_url=s.llm_base_url,
            reasoning_effort=s.llm_reasoning_effort,
            timeout_s=s.llm_timeout_s,
            api_key=llm_key.get_secret_value() if (llm_key := s.llm_api_key_effective) else None,
            max_retries=s.llm_max_retries,
            max_tokens=s.llm_max_tokens or None,
        )
        try:
            return provider.get_model()
        except LlmConfigurationError as exc:
            log.warning("llm.unavailable", provider=s.llm_provider, error=str(exc))
            return None

    def withheld(self) -> frozenset[Classification]:
        """Clasificaciones que el LLM configurado no puede recibir (ADR-033): las de documentos
        confidential/restricted si el proveedor es de la nube; con Ollama o sin LLM, ninguna."""
        return WITHHELD_FROM_CLOUD if self.settings.llm_provider in CLOUD_PROVIDERS else frozenset()

    def summary_model(self) -> BaseChatModel | None:
        """Modelo que genera los resúmenes (ADR-030), o ``None`` si no está configurado."""
        s = self.settings
        # Las fichas solo las genera un modelo local (ADR-030); WIKI_SUMMARY_MODEL nombra un
        # modelo del servidor propio, no uno de Claude (ADR-037).
        if not s.summary_model or s.llm_provider in ("none", "anthropic"):
            return None
        provider = InitChatModelProvider(
            s.llm_provider,
            s.summary_model,
            base_url=s.llm_base_url,
            reasoning_effort=s.llm_reasoning_effort,
            timeout_s=s.summary_timeout_s,
            api_key=llm_key.get_secret_value() if (llm_key := s.llm_api_key_effective) else None,
            max_retries=1,
            max_tokens=s.summary_max_tokens,
        )
        try:
            return provider.get_model()
        except LlmConfigurationError as exc:
            log.warning("summary_llm.unavailable", model=s.summary_model, error=str(exc))
            return None

    def registry(self) -> registry.SqliteRegistry:
        return registry.SqliteRegistry(Database(self.settings.registry_db, registry.MIGRATIONS))

    def index(self) -> fts_index.Fts5SearchIndex:
        db = Database(self.settings.index_db, fts_index.MIGRATIONS)
        expander = build_expander(self.settings.query_expansion)
        return fts_index.Fts5SearchIndex(
            db,
            self.settings.bm25_weights,
            expander,
            embedder=self.embedder(),
            window_chars=self.settings.embed_window_chars,
            embed_context=self.settings.embed_context,
        )

    def embedder(self) -> Embedder | None:
        s = self.settings
        if s.search_mode != "hybrid":
            return None
        if self._embedder is None:  # un solo modelo cargado por proceso
            if s.embed_provider == "ollama":
                base_url = s.embed_base_url or s.llm_base_url
                if not base_url:  # sin respaldo local: la dirección del servidor es obligatoria
                    raise ValueError(
                        "WIKI_EMBED_PROVIDER=ollama requiere WIKI_EMBED_BASE_URL "
                        "o WIKI_LLM_BASE_URL"
                    )
                self._embedder = OllamaEmbedder(
                    base_url,
                    s.embed_ollama_model,
                    dim=s.embed_ollama_dim,
                )
            else:
                self._embedder = OnnxEmbedder(s.embed_model, s.embed_onnx_file)
        return self._embedder

    def reranker(self) -> Reranker | None:
        s = self.settings
        if s.rerank == "none":
            return None
        if self._reranker is None:  # un solo modelo cargado por proceso
            self._reranker = OnnxCrossEncoder(
                s.rerank_model, s.rerank_onnx_file, max_length=s.rerank_max_length
            )
        return self._reranker

    def query_index(self, index: SearchIndex) -> SearchIndex:
        """Índice del camino de consulta: con rerank si está activo (ADR-028). La ingesta y las
        relaciones usan siempre el índice sin decorar."""
        s = self.settings
        query_index: SearchIndex = index
        embedder = self.embedder()
        if embedder is not None and isinstance(index, VectorSearch):  # semántica + BM25 (ADR-031)
            query_index = HybridSearchIndex(
                index,
                index,
                embedder,
                candidates=s.hybrid_candidates,
                weights=s.hybrid_weights,
                rrf_k=s.rrf_k,
            )
        reranker = self.reranker()
        if reranker is None:
            return query_index
        return RerankingSearchIndex(
            query_index,
            reranker,
            s.rerank_candidates,
            window_chars=s.rerank_window_chars,
            expand=build_expander(s.query_expansion),
        )

    def retrieval_config(self) -> dict[str, Any]:
        s = self.settings
        config: dict[str, Any] = {
            "strategy": "bm25-fts5",
            "tokenizer": "unicode61 remove_diacritics 2",
            "query_expansion": s.query_expansion,
            "bm25_weights": list(s.bm25_weights),
            "chunk_max_chars": s.chunk_max_chars,
            "rerank": s.rerank,
            "search_mode": s.search_mode,
        }
        if s.search_mode == "hybrid":
            config |= {
                "embed_provider": s.embed_provider,
                "embed_model": (
                    s.embed_ollama_model if s.embed_provider == "ollama" else s.embed_model
                ),
                "embed_onnx_file": s.embed_onnx_file,
                "embed_window_chars": s.embed_window_chars,
                "embed_context": s.embed_context,
                "hybrid_candidates": s.hybrid_candidates,
                "hybrid_weights": list(s.hybrid_weights),
                "rrf_k": s.rrf_k,
            }
        if s.rerank != "none":
            config |= {
                "rerank_model": s.rerank_model,
                "rerank_onnx_file": s.rerank_onnx_file,
                "rerank_candidates": s.rerank_candidates,
                "rerank_max_length": s.rerank_max_length,
                "rerank_window_chars": s.rerank_window_chars,
            }
        return config

    # -------------------------------------------------------------- arranque

    def prepare_storage(self) -> None:
        ensure_data_layout(self.settings.data_dir, (self.settings.default_workspace,))
        reg = self.registry()
        ws = self.settings.default_workspace
        if reg.get_workspace(ws) is None:
            reg.add_workspace(Workspace(ws, ws, ws.capitalize(), self.clock.now()))
        reg.db.close()

    @asynccontextmanager
    async def wiki_app(self) -> AsyncIterator[WikiApp]:
        """Aplicación completa con checkpointer SQLite asíncrono (ADR-015)."""
        self.prepare_storage()
        reg = self.registry()
        index = self.index()
        projects_store = SqliteProjectStore.open(str(self.settings.projects_db))
        projects = ProjectService(
            projects_store,
            self.clock,
            self.ids,
            lambda workspace: {d.doc_id for d in index.list_documents(workspace)},
        )
        root = self.settings.data_dir
        deps = IngestionDeps(
            jobs=registry.SqliteJobRepository(reg),
            documents=registry.SqliteDocumentRepository(reg),
            corpus=FilesystemCorpusStore(root),
            metadata=YamlMetadataStore(root),
            converter=self.converter(),
            reference=CompositeReferenceExtractor(),
            detector=SignatureFormatDetector(),
            index=index,
            relations=SqliteRelationStore(index.db),
            events=self.events,
            clock=self.clock,
            config=self.ingestion_config(),
        )
        store = self.telemetry_store()
        telemetry.install(store)
        try:
            async with AsyncSqliteSaver.from_conn_string(
                str(self.settings.checkpoints_db)
            ) as saver:
                graph = build_ingestion_graph(deps, saver)
                workspaces = registry.SqliteWorkspaceRepository(reg)
                model = self.chat_model()
                search_index = self.query_index(index)
                query = QueryService(
                    search_index,
                    deps.relations,
                    deps.metadata,
                    deps.corpus,
                    summaries=index,
                    reranker=self.reranker(),
                )
                chat_deps = ChatDeps(
                    query=replace(query, withheld=self.withheld()),  # solo el chat (ADR-033)
                    model=model,
                    max_steps=self.settings.agent_max_steps,
                    max_tool_chars=self.settings.agent_max_tool_chars,
                    max_turn_chars=self.settings.agent_max_turn_chars,
                    run_info=self.chat_run_info(),
                    prefetch=self.settings.agent_prefetch,
                    prefetch_read=self.settings.agent_prefetch_read,
                    projects=projects,
                    memory_chars=self.settings.agent_memory_chars,
                )
                chat = ChatService(
                    build_chat_graph(chat_deps, saver),
                    JsonlTraceStore(
                        self.settings.traces_dir, self.clock, self.settings.trace_retention_days
                    ),
                    projects,
                )
                with contextlib.suppress(Exception):  # la retención nunca impide arrancar
                    await self.prune_chat_threads(saver, chat, projects.project_thread_ids())
                yield WikiApp(
                    deps,
                    IngestionRunner(graph, deps),
                    self.ids,
                    workspaces,
                    chat,
                    llm_configured=model is not None,
                    chat_config=self.chat_run_info(),
                    judge_model=model,
                    query=query,
                    traces=store,
                    retrieval_config=self.retrieval_config(),
                    search_index=search_index,
                    summary_index=index,
                    withheld=self.withheld(),
                    projects=projects,
                    summary_model=self.summary_model(),
                    summary_config=SummaryConfig(
                        self.settings.summary_model,
                        max_chars_per_passage=self.settings.summary_passage_chars,
                    ),
                )
        finally:
            telemetry.install(NullTelemetry())
            store.close()
            reg.db.close()
            index.db.close()
            projects_store.db.close()

    def telemetry_store(self) -> SqliteTelemetryStore:
        s = self.settings
        secrets = [
            v.get_secret_value()
            for v in (s.llm_api_key, s.anthropic_api_key, s.docling_api_key)
            if v is not None
        ]
        return SqliteTelemetryStore(
            s.telemetry_db,
            content_mode=s.trace_content,
            content_retention_days=s.trace_retention_days,
            event_retention_days=s.trace_event_retention_days,
            secrets=secrets,
        )

    async def prune_chat_threads(
        self, saver: AsyncSqliteSaver, chat: ChatService, keep: set[str] | None = None
    ) -> int:
        """Retención de las conversaciones (ADR-019): hilos del chat, nunca los de ingesta ni los
        de un proyecto (``keep``, ADR-038)."""
        days = self.settings.chat_retention_days
        if not days:
            return 0
        async with saver.conn.execute(
            "SELECT DISTINCT thread_id FROM checkpoints WHERE thread_id NOT LIKE 'JOB-%'"
        ) as cursor:
            threads = [row[0] async for row in cursor if row[0] not in (keep or set())]
        cutoff = self.clock.now() - timedelta(days=days)
        return await chat.prune_threads(threads, cutoff)

    def chat_run_info(self) -> dict[str, Any]:
        """Configuración efectiva del chat que se registra en cada ejecución depurada."""
        s = self.settings
        return {
            "provider": s.llm_provider,
            "model": (s.llm_model_effective or None) if s.llm_provider != "none" else None,
            "base_url": s.llm_base_url,
            "context_window": s.llm_num_ctx,
            "max_steps": s.agent_max_steps,
            "max_tool_chars": s.agent_max_tool_chars,
            "max_turn_chars": s.agent_max_turn_chars,
            "max_tokens": s.llm_max_tokens or None,
            "prefetch": s.agent_prefetch,
            "prefetch_read": s.agent_prefetch_read,
            "summaries": s.summary_model or None,
        }

    @asynccontextmanager
    async def http_context(self) -> AsyncIterator[HttpContext]:
        async with self.wiki_app() as wiki:
            ctx = HttpContext(
                wiki,
                self.run_health,
                vault_sync_interval_s=self.settings.vault_sync_interval_s or None,
                summary_idle_s=self.settings.summary_idle_s or None,
            )
            ctx.worker(self.settings.default_workspace)  # arranca y reanuda pendientes
            yield ctx

    # -------------------------------------------------------------- diagnóstico

    def health_checks(self) -> list[HealthCheck]:
        s = self.settings
        api_key = s.docling_api_key.get_secret_value() if s.docling_api_key else None
        return [
            partial(check_data_dir, s.data_dir),
            check_sqlite_fts5,
            check_poppler,
            partial(check_docling, s.docling_url, api_key),
            partial(
                check_llm,
                s.llm_provider,
                s.llm_model_effective,
                llm_key.get_secret_value() if (llm_key := s.llm_api_key_effective) else None,
                s.llm_base_url,
                s.llm_num_ctx,
            ),
            *([partial(check_reranker, reranker)] if (reranker := self.reranker()) else []),
            *([partial(check_embedder, embedder)] if (embedder := self.embedder()) else []),
            *(
                [partial(check_vectors, lambda: self.index().missing_vectors(s.default_workspace))]
                if self.embedder() is not None
                else []
            ),
        ]

    def run_health(self) -> list[CheckResult]:
        return run_checks(self.health_checks())

    def now(self) -> datetime:
        return self.clock.now()


def build_container(settings: Settings | None = None) -> Container:
    return Container(settings=settings or Settings())
