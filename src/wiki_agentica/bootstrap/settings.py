"""Configuración por entorno (prefijo ``WIKI_``, archivo ``.env`` opcional)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from wiki_agentica.domain.states import (
    DEFAULT_CLASSIFICATION,
    Classification,
    PublicationPolicyMode,
    SourceFormat,
)

DEFAULT_CLAUDE_MODEL = "claude-sonnet-5-5"
LlmProvider = Literal["none", "groq", "ollama", "anthropic", "openai", "azure_openai"]

DEFAULT_SUPPORTED_FORMATS: tuple[SourceFormat, ...] = (
    SourceFormat.PDF,
    SourceFormat.DOCX,
    SourceFormat.XLSX,
    SourceFormat.PPTX,
    SourceFormat.HTML,
    SourceFormat.MARKDOWN,
    SourceFormat.CSV,
    SourceFormat.TXT,
    SourceFormat.PNG,
    SourceFormat.JPEG,
    SourceFormat.TIFF,
    SourceFormat.BMP,
    SourceFormat.WEBP,
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="WIKI_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # Docker Compose y los scripts pasan variables vacías cuando no están definidas:
        # una variable vacía cuenta como ausente (ADR-037).
        env_ignore_empty=True,
    )

    # --- ambiente: en "production" no se admite el proveedor Anthropic (ADR-037)
    environment: Literal["development", "production"] = "development"

    # --- datos y servidor
    data_dir: Path = Path("data")
    default_workspace: str = "default"
    host: str = "127.0.0.1"
    port: int = 8000
    max_upload_mb: int = Field(default=100, gt=0)
    log_level: str = "INFO"
    log_json: bool = True
    frontend_dist: Path = Path("frontend/dist")

    # --- Docling Serve (ADR-004)
    docling_url: str = "http://127.0.0.1:5001"
    docling_api_key: SecretStr | None = None
    docling_timeout_s: float = Field(default=600.0, gt=0)
    docling_poll_interval_s: float = Field(default=2.0, gt=0)
    docling_max_attempts: int = Field(default=3, ge=1)
    docling_heading_hierarchy: bool = True  # do_pdf_heading_hierarchy (ADR-017)

    # --- formatos (configuración, no código: §12)
    supported_formats: Annotated[tuple[SourceFormat, ...], NoDecode] = DEFAULT_SUPPORTED_FORMATS
    # Formatos de texto que se convierten sin Docling (ADR-026): md, txt y, opcionalmente, csv
    native_formats: Annotated[tuple[SourceFormat, ...], NoDecode] = (
        SourceFormat.MARKDOWN,
        SourceFormat.TXT,
    )
    # Reintentos manuales de un trabajo FAILED (guía §10: reintentos limitados)
    max_manual_retries: int = Field(default=3, ge=0)
    # Clasificación de los documentos subidos sin indicarla (ADR-027)
    default_classification: Classification = DEFAULT_CLASSIFICATION

    # --- validación y publicación (§11.5, §13.2)
    publication_policy: PublicationPolicyMode = PublicationPolicyMode.PROVISIONAL
    fidelity_token_threshold: float = Field(default=0.90, ge=0, le=1)
    fidelity_numeric_threshold: float = Field(default=0.95, ge=0, le=1)

    # --- chunking e índice (§16, §17)
    chunk_max_chars: int = Field(default=1800, gt=200)
    bm25_weights: tuple[float, float, float] = (2.0, 1.5, 1.0)
    # Expansión de consulta por raíz (F2-E7): none | truncate | snowball (requiere snowballstemmer)
    query_expansion: Literal["none", "truncate", "snowball"] = "snowball"
    # Búsqueda semántica + BM25 fusionadas con RRF (F2-E8, ADR-031; extra `rerank`)
    search_mode: Literal["bm25", "hybrid"] = "bm25"
    # onnx = local en CPU (por defecto) | ollama = el servidor de modelos (p. ej. nomic-embed-text);
    # con ollama, embed_base_url vacío usa la dirección del LLM. Cambiar de modelo: `wiki reindex`.
    embed_provider: Literal["onnx", "ollama"] = "onnx"
    embed_base_url: str = ""
    embed_ollama_model: str = "nomic-embed-text"
    embed_ollama_dim: int = Field(default=768, ge=1)
    embed_model: str = "Xenova/multilingual-e5-small"
    embed_onnx_file: str = "onnx/model_quantized.onnx"
    # Ventanas que se vectorizan por fragmento (0 = fragmento entero); 600 medido en ADR-031
    embed_window_chars: int = Field(default=600, ge=0)
    # Antepone «título > sección» a cada ventana al vectorizar (ADR-036). Cambiarlo: `wiki reindex`.
    embed_context: bool = False
    hybrid_candidates: int = Field(default=20, ge=2, le=100)
    rrf_k: int = Field(default=60, ge=1)
    # Pesos de la fusión: (semántica, BM25)
    hybrid_weights: tuple[float, float] = (1.0, 1.0)
    # Rerank de candidatos BM25 con un cross-encoder ONNX (F2-E10, ADR-028; extra `rerank`)
    rerank: Literal["none", "onnx"] = "none"
    rerank_model: str = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
    rerank_onnx_file: str = "onnx/model_quint8_avx2.onnx"
    # 10 candidatos y 256 tokens: mejor equilibrio calidad/latencia medido en ADR-028
    rerank_candidates: int = Field(default=10, ge=2, le=50)
    rerank_max_length: int = Field(default=256, ge=64, le=512)
    # Qué parte del fragmento ve el cross-encoder: full = el inicio (se trunca) | focus = la
    # ventana que más se parece a la pregunta (H1). 0 = full.
    rerank_window_chars: int = Field(default=0, ge=0)

    # --- LLM (ADR-009)
    llm_provider: LlmProvider = "none"
    llm_model: str = ""
    llm_base_url: str | None = None
    llm_reasoning_effort: str | None = None  # ollama: "none" por defecto; gpt-oss: low|medium|high
    # Clave del proveedor: se acepta WIKI_LLM_API_KEY o GROQ_API_KEY (también desde .env).
    llm_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("WIKI_LLM_API_KEY", "GROQ_API_KEY")
    )
    # Anthropic (Claude), ADR-037: modelo propio (WIKI_LLM_MODEL sigue siendo el del servidor local;
    # vacío = claude-sonnet-5-5) y clave estándar ANTHROPIC_API_KEY (sin prefijo, solo del entorno).
    claude_model: str = ""
    anthropic_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("ANTHROPIC_API_KEY")
    )
    llm_timeout_s: float = Field(default=600.0, gt=0)
    agent_max_steps: int = Field(default=6, ge=1)
    # Memoria de los hilos de proyecto (ADR-041): caracteres de turnos anteriores que se reenvían
    agent_memory_chars: int = Field(default=6000, ge=0)
    # Presupuesto de contexto (Groq gratuito: 8 000 tokens/minuto por petición)
    agent_max_tool_chars: int = Field(default=6000, ge=500)
    agent_max_turn_chars: int = Field(default=14000, ge=2000)
    # Búsqueda previa (F2-E6): buscar y leer antes de la primera llamada al LLM
    agent_prefetch: bool = True
    agent_prefetch_read: int = Field(default=2, ge=0, le=5)
    llm_max_retries: int = Field(default=6, ge=0)  # 429: el SDK espera retry-after
    # Tope de tokens por respuesta del LLM (0 = sin tope): evita generaciones desbocadas
    llm_max_tokens: int = Field(default=1024, ge=0)
    # Ventana de contexto real del modelo, en tokens. Ollama no la acepta por su API compatible
    # con OpenAI: se fija en el servidor (OLLAMA_CONTEXT_LENGTH) o en un Modelfile. Aquí solo se
    # declara para que doctor la verifique y --debug avise cuando el prompt la excede.
    llm_num_ctx: int | None = Field(default=None, gt=0)

    # --- resúmenes generados (ADR-030): modelo del mismo proveedor que el chat; vacío = desactivado
    summary_model: str = ""
    summary_max_tokens: int = Field(default=700, ge=100)
    summary_timeout_s: float = Field(default=1800.0, gt=0)
    summary_passage_chars: int = Field(default=9000, ge=2000)
    # El worker del servidor resume documentos pendientes cuando lleva este tiempo sin trabajo;
    # 0 = solo a mano (`wiki summarize`).
    summary_idle_s: float = Field(default=120.0, ge=0)

    # --- bóveda Obsidian (F2-E4): segundos entre búsquedas de ediciones manuales; 0 = desactivado
    vault_sync_interval_s: float = Field(default=5.0, ge=0)

    # --- volcados de depuración del chat (T1, ADR-018): locales, con retención
    trace_retention_days: int = Field(default=7, ge=1)

    # --- telemetría (F2-E2, ADR-019/020): data/db/telemetry.sqlite
    trace_content: Literal["off", "local"] = "off"  # "local": guarda el texto (7 días)
    trace_event_retention_days: int = Field(default=30, ge=1)
    chat_retention_days: int = Field(default=30, ge=0)  # hilos del chat sin actividad; 0 = nunca

    @model_validator(mode="after")
    def _claude_not_in_production(self) -> Settings:
        if self.llm_provider == "anthropic" and self.environment == "production":
            raise ValueError(
                "WIKI_LLM_PROVIDER=anthropic no se admite con WIKI_ENVIRONMENT=production: "
                "los documentos saldrían hacia un proveedor externo (ADR-037)"
            )
        return self

    @property
    def llm_model_effective(self) -> str:
        """Modelo del chat: con Anthropic, ``WIKI_CLAUDE_MODEL`` o el predeterminado."""
        if self.llm_provider == "anthropic":
            return self.claude_model.strip() or DEFAULT_CLAUDE_MODEL
        return self.llm_model

    @property
    def llm_api_key_effective(self) -> SecretStr | None:
        """Clave del proveedor activo (Anthropic usa ``ANTHROPIC_API_KEY``)."""
        return self.anthropic_api_key if self.llm_provider == "anthropic" else self.llm_api_key

    @field_validator("supported_formats", "native_formats", mode="before")
    @classmethod
    def _split_formats(cls, value: object) -> object:
        if isinstance(value, str):
            return tuple(part.strip().lower() for part in value.split(",") if part.strip())
        return value

    # --- rutas derivadas (§15.1)
    @property
    def db_dir(self) -> Path:
        return self.data_dir / "db"

    @property
    def registry_db(self) -> Path:
        return self.db_dir / "registry.sqlite"

    @property
    def index_db(self) -> Path:
        return self.db_dir / "index.sqlite"

    @property
    def projects_db(self) -> Path:
        return self.db_dir / "projects.sqlite"

    @property
    def telemetry_db(self) -> Path:
        return self.db_dir / "telemetry.sqlite"

    @property
    def traces_dir(self) -> Path:
        return self.data_dir / "traces"

    @property
    def checkpoints_db(self) -> Path:
        return self.db_dir / "checkpoints.sqlite"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024
