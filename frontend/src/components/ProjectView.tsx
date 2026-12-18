import { useCallback, useEffect, useState } from "react";
import {
  deleteProject, deleteThread, getThread, listThreads, renameThread, updateProject,
  type Project, type ThreadInfo,
} from "../api";
import { ChatPanel, fromSaved, type Turn } from "./ChatPanel";
import { NotesPanel } from "./NotesPanel";
import { PolicyList } from "./PolicyList";
import { ProjectForm } from "./ProjectForm";
import type { ViewerTarget } from "./SourceViewer";

const CHUNK_IDS = /\s*\[DOC-\d{6,}@v\d+#c\d{4,}\]/g;

/** Un proyecto: hilos guardados, chat limitado a sus documentos, notas y políticas propias. */
export function ProjectView({ project, onChanged, onClose, onOpen }: {
  project: Project;
  onChanged: (p: Project | null) => void;
  onClose: () => void;
  onOpen: (t: ViewerTarget) => void;
}) {
  const [threads, setThreads] = useState<ThreadInfo[]>([]);
  const [active, setActive] = useState<string | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [chatKey, setChatKey] = useState(0);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<{ text: string; thread: string | null } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(() => {
    listThreads(project.id).then(setThreads).catch((e) => setError(String(e)));
  }, [project.id]);
  useEffect(refresh, [refresh]);

  async function open(threadId: string | null) {
    setError(null);
    try {
      const saved = threadId ? await getThread(project.id, threadId) : null;
      setTurns(saved ? saved.turns.map((t) => fromSaved(threadId as string, t)) : []);
      setActive(threadId);
      setChatKey((k) => k + 1); // remonta el chat con el hilo elegido
    } catch (e) {
      setError(String(e));
    }
  }

  async function rename(t: ThreadInfo) {
    const title = window.prompt("Nuevo título del hilo", t.title);
    if (!title?.trim()) return;
    try {
      await renameThread(project.id, t.thread_id, title);
      refresh();
    } catch (e) {
      setError(String(e));
    }
  }

  async function remove(t: ThreadInfo) {
    if (!window.confirm(`¿Eliminar el hilo «${t.title}»?`)) return;
    try {
      await deleteThread(project.id, t.thread_id);
      if (active === t.thread_id) await open(null);
      refresh();
    } catch (e) {
      setError(String(e));
    }
  }

  async function removeProject() {
    if (!window.confirm(`¿Eliminar el proyecto «${project.name}» con sus hilos, notas y políticas?`)) return;
    try {
      await deleteProject(project.id);
      onChanged(null);
      onClose();
    } catch (e) {
      setError(String(e));
    }
  }

  if (editing) {
    return (
      <section className="project">
        <h2>Editar proyecto</h2>
        <ProjectForm
          initial={project}
          submitLabel="Guardar cambios"
          onCancel={() => setEditing(false)}
          onSubmit={async (input) => {
            onChanged(await updateProject(project.id, input));
            setEditing(false);
          }}
        />
      </section>
    );
  }

  return (
    <section className="project">
      <header className="project-head">
        <button onClick={onClose}>← Proyectos</button>
        <div>
          <h2>{project.name}</h2>
          {project.topic && <p className="muted">{project.topic}</p>}
        </div>
        <div className="row">
          <button onClick={() => setEditing(true)}>Editar</button>
          <button className="danger" onClick={removeProject}>Eliminar</button>
        </div>
      </header>
      {error && <p className="error">{error}</p>}
      <div className="project-body">
        <aside className="threads">
          <button className="primary" onClick={() => open(null)}>Nuevo hilo</button>
          <ul>
            {threads.map((t) => (
              <li key={t.thread_id} className={t.thread_id === active ? "active" : ""}>
                <button className="link" onClick={() => open(t.thread_id)}>{t.title}</button>
                <span className="thread-actions">
                  <button className="link" aria-label={`Renombrar ${t.title}`} onClick={() => rename(t)}>✎</button>
                  <button className="link" aria-label={`Eliminar ${t.title}`} onClick={() => remove(t)}>🗑</button>
                </span>
              </li>
            ))}
            {threads.length === 0 && <li className="muted">Sin hilos todavía</li>}
          </ul>
        </aside>
        <div className="project-chat">
          <ChatPanel
            key={chatKey}
            onOpen={onOpen}
            projectId={project.id}
            threadId={active}
            initialTurns={turns}
            onThreadCreated={(id) => setActive(id)}
            onTurnDone={refresh}
            onSaveNote={(answer, thread) =>
              setDraft({ text: answer.replace(CHUNK_IDS, "").trim().slice(0, 600), thread })}
          />
        </div>
        <aside className="project-side">
          <details open={draft !== null}>
            <summary>Notas del proyecto</summary>
            <NotesPanel projectId={project.id} draft={draft} onDraftUsed={() => setDraft(null)} />
          </details>
          <details>
            <summary>Políticas del proyecto</summary>
            <PolicyList projectId={project.id} />
          </details>
          <details>
            <summary>Contexto y documentos</summary>
            <p>{project.context || <span className="muted">Sin contexto</span>}</p>
            <p className="muted">{project.doc_ids.length} documento(s): {project.doc_ids.join(", ")}</p>
          </details>
        </aside>
      </div>
    </section>
  );
}
