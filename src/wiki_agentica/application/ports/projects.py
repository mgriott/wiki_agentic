"""Puerto de persistencia de proyectos, políticas, notas e hilos (ADR-038)."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from wiki_agentica.domain.projects import (
    Policy,
    PolicyScope,
    Project,
    ProjectNote,
    ThreadInfo,
    ThreadTurn,
)


@runtime_checkable
class ProjectStore(Protocol):
    # -- proyectos
    def add_project(self, project: Project) -> None: ...

    def get_project(self, project_id: str) -> Project | None: ...

    def list_projects(self, workspace_id: str) -> list[Project]:
        """Del más reciente al más antiguo (por ``updated_at``)."""
        ...

    def update_project(self, project: Project) -> None: ...

    def delete_project(self, project_id: str) -> list[str]:
        """Borra en cascada políticas, notas, hilos y turnos; devuelve los hilos borrados."""
        ...

    # -- políticas
    def add_policy(self, policy: Policy) -> None: ...

    def get_policy(self, policy_id: str) -> Policy | None: ...

    def list_policies(self, scope: PolicyScope, project_id: str | None = None) -> list[Policy]: ...

    def update_policy(self, policy: Policy) -> None: ...

    def delete_policy(self, policy_id: str) -> None: ...

    def active_policies(self, project_id: str) -> list[Policy]:
        """Globales activas y luego las activas del proyecto, en orden de creación."""
        ...

    # -- notas (memoria del proyecto)
    def add_note(self, note: ProjectNote) -> None: ...

    def get_note(self, note_id: str) -> ProjectNote | None: ...

    def list_notes(self, project_id: str) -> list[ProjectNote]: ...

    def delete_note(self, note_id: str) -> None: ...

    # -- hilos
    def ensure_thread(self, info: ThreadInfo) -> ThreadInfo:
        """Registra el hilo si no existe; devuelve el existente en caso contrario."""
        ...

    def get_thread(self, thread_id: str) -> ThreadInfo | None: ...

    def list_threads(self, project_id: str) -> list[ThreadInfo]:
        """Del más reciente al más antiguo."""
        ...

    def rename_thread(self, thread_id: str, title: str) -> None: ...

    def delete_thread(self, thread_id: str) -> None: ...

    def add_turn(self, turn: ThreadTurn) -> None:
        """Agrega el turno y actualiza ``updated_at`` del hilo."""
        ...

    def list_turns(self, thread_id: str) -> list[ThreadTurn]: ...

    def project_thread_ids(self) -> set[str]:
        """Todos los hilos que pertenecen a algún proyecto (no se podan por retención)."""
        ...

    # -- ajustes globales
    def get_setting(self, key: str, default: str) -> str: ...

    def set_setting(self, key: str, value: str) -> None: ...
