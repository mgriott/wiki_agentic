"""Proyectos, políticas, notas e hilos del chat (ADR-038, ADR-039, ADR-040). Sin E/S."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

from wiki_agentica.domain.errors import InvalidIdentifierError, ProjectValidationError
from wiki_agentica.domain.identifiers import parse_doc_id

MAX_NAME = 120
MAX_TOPIC = 200
MAX_CONTEXT = 4000
MAX_POLICY_TITLE = 120
MAX_POLICY_TEXT = 1000
MAX_NOTE = 600
MAX_THREAD_TITLE = 120
# Tope de lo que se inyecta al prompt: protege la ventana del modelo local (8–32 k tokens).
MAX_POLICIES_PROMPT_CHARS = 3000
MAX_NOTES_PROMPT_CHARS = 3000

STRICT_CITATIONS = "strict_citations"


class PolicyScope(StrEnum):
    GLOBAL = "global"
    PROJECT = "project"


@dataclass(frozen=True, slots=True)
class Project:
    id: str
    workspace_id: str
    name: str
    topic: str
    context: str
    doc_ids: tuple[str, ...]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class Policy:
    id: str
    scope: PolicyScope
    project_id: str | None
    title: str
    text: str
    enabled: bool
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ProjectNote:
    id: str
    project_id: str
    text: str
    source_thread: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ThreadInfo:
    thread_id: str
    project_id: str
    title: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ThreadTurn:
    thread_id: str
    seq: int
    question: str
    answer: str
    citations: tuple[dict[str, Any], ...]
    warnings: tuple[str, ...]
    evidence_insufficient: bool
    created_at: datetime


@dataclass(frozen=True, slots=True)
class FixedRule:
    """Regla no editable que se muestra en la sección de políticas."""

    id: str
    title: str
    description: str
    enforcement: str  # dónde se aplica: «código», «prompt» o «código y prompt»


FIXED_RULES: tuple[FixedRule, ...] = (
    FixedRule(
        "only-wiki",
        "Solo la wiki",
        "El asistente responde únicamente con fragmentos de los documentos del proyecto, que "
        "obtiene con las herramientas de búsqueda y lectura. No busca en internet ni completa "
        "con el conocimiento del modelo.",
        "prompt y herramientas (no tiene otras)",
    ),
    FixedRule(
        "model-role",
        "El modelo no es una fuente",
        "El modelo solo ayuda a formular la búsqueda y a redactar la respuesta con la evidencia "
        "recuperada; nunca aporta hechos propios.",
        "prompt",
    ),
    FixedRule(
        "cite-retrieved",
        "Citas solo de lo recuperado",
        "Cada afirmación lleva el identificador del fragmento. Un identificador que ninguna "
        "herramienta devolvió se detecta y se rechaza.",
        "código (verificación determinista)",
    ),
    FixedRule(
        "context-not-source",
        "El contexto y las notas no se citan",
        "El tema, el contexto y las notas del proyecto orientan la búsqueda y el tono, pero no "
        "son evidencia: no se pueden citar ni usar como respuesta.",
        "prompt y código",
    ),
    FixedRule(
        "project-scope",
        "Solo los documentos del proyecto",
        "La búsqueda, las lecturas y los listados quedan limitados a los documentos elegidos. "
        "Un identificador de otro documento devuelve error.",
        "código",
    ),
    FixedRule(
        "classification",
        "Clasificación de documentos",
        "Con un modelo en la nube (p. ej. Claude), los documentos confidential y restricted "
        "no se muestran al chat (ADR-033).",
        "código",
    ),
    FixedRule(
        "no-evidence",
        "Sin evidencia, no se responde",
        "Si ningún fragmento contiene la respuesta, el asistente lo dice y no completa. El "
        "interruptor «Bloquear respuestas sin citas válidas» refuerza esto por código.",
        "prompt y código",
    ),
)


def _clean(value: str, label: str, max_len: int, *, required: bool = False) -> str:
    text = (value or "").strip()
    if required and not text:
        raise ProjectValidationError(f"{label} es obligatorio")
    if len(text) > max_len:
        raise ProjectValidationError(f"{label} excede {max_len} caracteres")
    return text


def clean_doc_ids(doc_ids: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    """Sin duplicados, en orden, y todos con formato ``DOC-…``. Al menos uno."""
    seen: dict[str, None] = {}
    for raw in doc_ids:
        doc_id = raw.strip()
        try:
            parse_doc_id(doc_id)
        except InvalidIdentifierError as exc:
            raise ProjectValidationError(str(exc)) from exc
        seen.setdefault(doc_id)
    if not seen:
        raise ProjectValidationError("elige al menos un documento para el proyecto")
    return tuple(seen)


def clean_project_fields(
    name: str, topic: str, context: str, doc_ids: list[str] | tuple[str, ...]
) -> tuple[str, str, str, tuple[str, ...]]:
    return (
        _clean(name, "el nombre", MAX_NAME, required=True),
        _clean(topic, "el tema", MAX_TOPIC),
        _clean(context, "el contexto", MAX_CONTEXT),
        clean_doc_ids(doc_ids),
    )


def clean_policy_fields(title: str, text: str) -> tuple[str, str]:
    return (
        _clean(title, "el título", MAX_POLICY_TITLE, required=True),
        _clean(text, "el texto de la política", MAX_POLICY_TEXT, required=True),
    )


def clean_note(text: str) -> str:
    return _clean(text, "la nota", MAX_NOTE, required=True)


def clean_thread_title(title: str) -> str:
    return _clean(title, "el título del hilo", MAX_THREAD_TITLE, required=True)


def default_thread_title(question: str) -> str:
    """Título inicial de un hilo: la primera pregunta, en una línea y acotada."""
    line = " ".join(question.split())
    return line if len(line) <= 80 else line[:79].rstrip() + "…"


def fit_lines(items: list[str], limit: int) -> list[str]:
    """Conserva los elementos que caben en ``limit`` caracteres, en orden (el resto se omite)."""
    out: list[str] = []
    used = 0
    for item in items:
        used += len(item) + 1
        if used > limit:
            break
        out.append(item)
    return out
