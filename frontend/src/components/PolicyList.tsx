import { useCallback, useEffect, useState } from "react";
import { addPolicy, deletePolicy, listPolicies, updatePolicy, type Policy } from "../api";

/** Políticas editables (ADR-040): globales (`projectId` null) o de un proyecto. */
export function PolicyList({ projectId = null }: { projectId?: string | null }) {
  const [policies, setPolicies] = useState<Policy[]>([]);
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(() => {
    listPolicies(projectId).then(setPolicies).catch((e) => setError(String(e)));
  }, [projectId]);
  useEffect(refresh, [refresh]);

  const run = async (action: () => Promise<unknown>) => {
    setError(null);
    try {
      await action();
      refresh();
    } catch (e) {
      setError(String(e));
    }
  };

  const add = () =>
    run(async () => {
      await addPolicy(title, text, projectId);
      setTitle("");
      setText("");
    });

  return (
    <div className="policy-list">
      {policies.length === 0 && <p className="muted">Todavía no hay políticas {projectId ? "de este proyecto" : "globales"}.</p>}
      <ul>
        {policies.map((p) => (
          <li key={p.id} className={p.enabled ? "" : "disabled"}>
            <label>
              <input type="checkbox" checked={p.enabled} aria-label={`Activar ${p.title}`}
                     onChange={(e) => run(() => updatePolicy(p.id, { enabled: e.target.checked }))} />
              <strong>{p.title}</strong>
            </label>
            <p>{p.text}</p>
            <button className="link" onClick={() => run(() => deletePolicy(p.id))}>Eliminar</button>
          </li>
        ))}
      </ul>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); add(); }}>
        <input placeholder="Título (p. ej. Tono)" value={title} maxLength={120}
               onChange={(e) => setTitle(e.target.value)} />
        <textarea placeholder="Instrucción (p. ej. Responde en tono formal y en viñetas)" value={text}
                  rows={2} maxLength={1000} onChange={(e) => setText(e.target.value)} />
        <button className="primary" disabled={!title.trim() || !text.trim()}>Agregar política</button>
      </form>
      {error && <p className="error">{error}</p>}
    </div>
  );
}
