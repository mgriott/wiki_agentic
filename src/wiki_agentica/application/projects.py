"""Casos de uso de proyectos, políticas, notas e hilos (ADR-038/039/040)."""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from typing import Any

from wiki_agentica.application.ports import Clock, IdGenerator, ProjectStore
from wiki_agentica.domain.errors import NotFoundError, ProjectValidationError
from wiki_agentica.domain.projects import (
    STRICT_CITATIONS,
    Policy,
    PolicyScope,
    Project,
    ProjectNote,
    ThreadInfo,
    ThreadTurn,
    clean_note,
    clean_policy_fields,
    clean_project_fields,
    clean_thread_title,
    default_thread_title,
)


@dataclass(frozen=True, slots=True)
class ProjectContext:
    """Lo que el chat de un proyecto recibe: orienta, nunca es evidencia ni se cita."""

    project: Project
    policies: tuple[Policy, ...]
    notes: tuple[ProjectNote, ...]
    strict_citations: bool


class ProjectService:
    def __init__(
        self,
        store: ProjectStore,
        clock: Clock,
        ids: IdGenerator,
        published: Callable[[str], Collection[str]],
    ) -> None:
        """``published(workspace_id)`` = ``doc_id`` de los documentos publicados del workspace."""
        self.store = store
        self.clock = clock
        self.ids = ids
        self.published = published

    # ---------------------------------------------------------------- proyectos

    def _check_docs(self, workspace_id: str, doc_ids: tuple[str, ...]) -> None:
        available = set(self.published(workspace_id))
        missing = [d for d in doc_ids if d not in available]
        if missing:
            raise ProjectValidationError(
                f"documentos no publicados o inexistentes: {', '.join(missing)}"
            )

    def create_project(
        self, workspace_id: str, name: str, topic: str, context: str, doc_ids: list[str]
    ) -> Project:
        name, topic, context, docs = clean_project_fields(name, topic, context, doc_ids)
        self._check_docs(workspace_id, docs)
        now = self.clock.now()
        project = Project(
            self.ids.new_id("PRJ"), workspace_id, name, topic, context, docs, now, now
        )
        self.store.add_project(project)
        return project

    def get_project(self, project_id: str, workspace_id: str | None = None) -> Project:
        project = self.store.get_project(project_id)
        if project is None or (workspace_id is not None and project.workspace_id != workspace_id):
            raise NotFoundError(f"No existe el proyecto {project_id!r}")
        return project

    def list_projects(self, workspace_id: str) -> list[Project]:
        return self.store.list_projects(workspace_id)

    def update_project(
        self,
        project_id: str,
        *,
        name: str | None = None,
        topic: str | None = None,
        context: str | None = None,
        doc_ids: list[str] | None = None,
    ) -> Project:
        current = self.get_project(project_id)
        n, t, c, docs = clean_project_fields(
            current.name if name is None else name,
            current.topic if topic is None else topic,
            current.context if context is None else context,
            list(current.doc_ids) if doc_ids is None else doc_ids,
        )
        if doc_ids is not None:
            self._check_docs(current.workspace_id, docs)
        updated = replace(
            current, name=n, topic=t, context=c, doc_ids=docs, updated_at=self.clock.now()
        )
        self.store.update_project(updated)
        return updated

    def delete_project(self, project_id: str) -> list[str]:
        """Devuelve los hilos borrados (el llamador limpia su estado en el checkpointer)."""
        self.get_project(project_id)
        return self.store.delete_project(project_id)

    def context(self, project_id: str) -> ProjectContext:
        project = self.get_project(project_id)
        return ProjectContext(
            project,
            tuple(self.store.active_policies(project_id)),
            tuple(self.store.list_notes(project_id)),
            self.strict_citations(),
        )

    # ---------------------------------------------------------------- políticas

    def list_policies(self, scope: PolicyScope, project_id: str | None = None) -> list[Policy]:
        if scope is PolicyScope.PROJECT:
            if project_id is None:
                raise ProjectValidationError("una política de proyecto necesita project_id")
            self.get_project(project_id)
        return self.store.list_policies(scope, project_id if scope is PolicyScope.PROJECT else None)

    def add_policy(
        self,
        scope: PolicyScope,
        title: str,
        text: str,
        project_id: str | None = None,
        enabled: bool = True,
    ) -> Policy:
        title, text = clean_policy_fields(title, text)
        if scope is PolicyScope.PROJECT:
            if project_id is None:
                raise ProjectValidationError("una política de proyecto necesita project_id")
            self.get_project(project_id)
        else:
            project_id = None
        policy = Policy(
            self.ids.new_id("POL"), scope, project_id, title, text, enabled, self.clock.now()
        )
        self.store.add_policy(policy)
        return policy

    def get_policy(self, policy_id: str) -> Policy:
        policy = self.store.get_policy(policy_id)
        if policy is None:
            raise NotFoundError(f"No existe la política {policy_id!r}")
        return policy

    def update_policy(
        self,
        policy_id: str,
        *,
        title: str | None = None,
        text: str | None = None,
        enabled: bool | None = None,
    ) -> Policy:
        current = self.get_policy(policy_id)
        t, x = clean_policy_fields(
            current.title if title is None else title, current.text if text is None else text
        )
        updated = replace(
            current, title=t, text=x, enabled=current.enabled if enabled is None else enabled
        )
        self.store.update_policy(updated)
        return updated

    def delete_policy(self, policy_id: str) -> None:
        self.get_policy(policy_id)
        self.store.delete_policy(policy_id)

    def strict_citations(self) -> bool:
        return self.store.get_setting(STRICT_CITATIONS, "1") == "1"

    def set_strict_citations(self, value: bool) -> None:
        self.store.set_setting(STRICT_CITATIONS, "1" if value else "0")

    # ---------------------------------------------------------------- notas

    def list_notes(self, project_id: str) -> list[ProjectNote]:
        self.get_project(project_id)
        return self.store.list_notes(project_id)

    def add_note(self, project_id: str, text: str, source_thread: str | None = None) -> ProjectNote:
        self.get_project(project_id)
        note = ProjectNote(
            self.ids.new_id("NOT"), project_id, clean_note(text), source_thread, self.clock.now()
        )
        self.store.add_note(note)
        return note

    def delete_note(self, project_id: str, note_id: str) -> None:
        note = self.store.get_note(note_id)
        if note is None or note.project_id != project_id:
            raise NotFoundError(f"No existe la nota {note_id!r}")
        self.store.delete_note(note_id)

    # ---------------------------------------------------------------- hilos

    def list_threads(self, project_id: str) -> list[ThreadInfo]:
        self.get_project(project_id)
        return self.store.list_threads(project_id)

    def get_thread(self, project_id: str, thread_id: str) -> ThreadInfo:
        info = self.store.get_thread(thread_id)
        if info is None or info.project_id != project_id:
            raise NotFoundError(f"No existe el hilo {thread_id!r} en este proyecto")
        return info

    def thread_belongs_elsewhere(self, project_id: str, thread_id: str) -> bool:
        """``True`` si el hilo ya existe y es de otro proyecto (no se puede reutilizar)."""
        info = self.store.get_thread(thread_id)
        return info is not None and info.project_id != project_id

    def rename_thread(self, project_id: str, thread_id: str, title: str) -> ThreadInfo:
        info = self.get_thread(project_id, thread_id)
        title = clean_thread_title(title)
        self.store.rename_thread(thread_id, title)
        return replace(info, title=title)

    def delete_thread(self, project_id: str, thread_id: str) -> None:
        self.get_thread(project_id, thread_id)
        self.store.delete_thread(thread_id)

    def turns(self, project_id: str, thread_id: str) -> list[ThreadTurn]:
        self.get_thread(project_id, thread_id)
        return self.store.list_turns(thread_id)

    def record_turn(
        self,
        project_id: str,
        thread_id: str,
        question: str,
        answer: str,
        citations: list[dict[str, Any]],
        warnings: list[str],
        evidence_insufficient: bool,
    ) -> ThreadTurn:
        """Guarda un turno terminado; crea el hilo con la primera pregunta como título."""
        now = self.clock.now()
        self.store.ensure_thread(
            ThreadInfo(thread_id, project_id, default_thread_title(question), now, now)
        )
        turn = ThreadTurn(
            thread_id,
            len(self.store.list_turns(thread_id)) + 1,
            question,
            answer,
            tuple(citations),
            tuple(warnings),
            evidence_insufficient,
            now,
        )
        self.store.add_turn(turn)
        return turn

    def project_thread_ids(self) -> set[str]:
        return self.store.project_thread_ids()
