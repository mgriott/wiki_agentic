"""Configuración del grafo de ingesta (la arma ``bootstrap`` desde ``Settings``)."""

from __future__ import annotations

from dataclasses import dataclass, field

from wiki_agentica.application.ports.conversion import ConversionOptions
from wiki_agentica.domain.fidelity import FidelityThresholds
from wiki_agentica.domain.policies import FormatPolicy, PublicationPolicy
from wiki_agentica.domain.states import DEFAULT_CLASSIFICATION, Classification


@dataclass(frozen=True, slots=True)
class IngestionConfig:
    format_policy: FormatPolicy
    publication_policy: PublicationPolicy = field(default_factory=PublicationPolicy)
    fidelity: FidelityThresholds = field(default_factory=FidelityThresholds)
    conversion: ConversionOptions = field(default_factory=ConversionOptions)
    chunk_max_chars: int = 1800
    convert_max_attempts: int = 3
    max_manual_retries: int = 3  # reintentos manuales de un trabajo FAILED (guía §10)
    default_classification: Classification = DEFAULT_CLASSIFICATION  # ADR-027
    convert_initial_backoff_s: float = 2.0
