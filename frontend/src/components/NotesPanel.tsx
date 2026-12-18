import { useCallback, useEffect, useState } from "react";
import { addNote, deleteNote, listNotes, type Note } from "../api";

/** Memoria del proyecto (ADR-039): notas que orientan al asistente; nunca son fuente ni se citan. */
export function NotesPanel({ projectId, draft, onDraftUsed }: {
  projectId: string;
  /** Texto propuesto (p. ej. «Guardar como nota» sobre una respuesta); la persona lo edita y aprueba. */
  draft?: { text: string; thread: string | null } | null;
  onDraftUsed?: () => void;
}) {
  const [notes, setNotes] = useState<Note[]>([]);
  const [text, setText] = useState("");
  const [source, setSource] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(() => {
    listNotes(projectId).then(setNotes).catch((e) => setError(String(e)));
  }, [projectId]);
  useEffect(refresh, [refresh]);

  useEffect(() => {
    if (draft) {
      setText(draft.text);
      setSource(draft.thread);
    }
  }, [draft]);

  async function save() {
    setError(null);
    try {
      await addNote(projectId, text, source);
      setText("");
      setSource(null);
      onDraftUsed?.();
      refresh();
    } catch (e) {
      setError(String(e));
    }
  }

  async function remove(id: string) {
    try {
      await deleteNote(projectId, id);
      refresh();
    } catch (e) {
      setError(String(e));
    }
  }

  return (
    <div className="notes">
      <p className="muted">
        Las notas orientan al asistente (preferencias, aclaraciones). <strong>No son fuente</strong>: nunca se citan.
      </p>
      <ul>
        {notes.map((n) => (
          <li key={n.id}>
            {n.text} <button className="link" onClick={() => remove(n.id)}>Eliminar</button>
          </li>
        ))}
      </ul>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); save(); }}>
        <textarea placeholder="Nueva nota…" rows={3} maxLength={600} value={text}
                  onChange={(e) => setText(e.target.value)} />
        <button className="primary" disabled={!text.trim()}>Guardar nota</button>
      </form>
      {error && <p className="error">{error}</p>}
    </div>
  );
}
