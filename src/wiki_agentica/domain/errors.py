"""Errores del dominio."""

from __future__ import annotations


class DomainError(Exception):
    """Base de todos los errores del dominio."""


class InvalidStateTransitionError(DomainError):
    """Se intentó una transición no permitida por la máquina de estados (§10.2)."""

    def __init__(self, entity: str, source: str, target: str) -> None:
        super().__init__(f"{entity}: transición no permitida {source} -> {target}")
        self.entity = entity
        self.source = source
        self.target = target


class InvalidIdentifierError(DomainError):
    """Un identificador (doc_id, chunk_id, job_id…) no respeta su formato."""


class ProjectValidationError(DomainError):
    """Datos inválidos de un proyecto, política, nota o hilo."""


class NotFoundError(DomainError):
    """No existe la entidad pedida (documento, proyecto, hilo…)."""
