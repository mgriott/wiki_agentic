import { useEffect, useState } from "react";
import { listDocuments, type DocumentItem, type Project, type ProjectInput } from "../api";

/** Crear o editar un proyecto: nombre, tema, contexto y los documentos que su chat puede consultar. */
export function ProjectForm({ initial, submitLabel, onSubmit, onCancel }: {
  initial?: Project;
  submitLabel: string;
  onSubmit: (input: ProjectInput) => Promise<void>;
  onCancel?: () => void;
}) {
  const [name, setName] = useState(initial?.name ?? "");
  const [topic, setTopic] = useState(initial?.topic ?? "");
  const [context, setContext] = useState(initial?.context ?? "");
  const [selected, setSelected] = useState<string[]>(initial?.doc_ids ?? []);
  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    listDocuments()
      .then((all) => setDocs(all.filter((d) => d.publication_status.toLowerCase() === "published")))
      .catch((e) => setError(String(e)));
  }, []);

  const toggle = (id: string) =>
    setSelected((cur) => (cur.includes(id) ? cur.filter((d) => d !== id) : [...cur, id]));
  const allSelected = docs.length > 0 && docs.every((d) => selected.includes(d.doc_id));
  const toggleAll = () => setSelected(allSelected ? [] : docs.map((d) => d.doc_id));

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      await onSubmit({ name, topic, context, doc_ids: selected });
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="stack project-form" onSubmit={(e) => { e.preventDefault(); submit(); }}>
      <label>Nombre
        <input value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
      </label>
      <label>Tema
        <input value={topic} maxLength={200} placeholder="De qué trata el proyecto"
               onChange={(e) => setTopic(e.target.value)} />
      </label>
      <label>Contexto
        <textarea value={context} rows={4} maxLength={4000}
                  placeholder="Quién pregunta, para qué, qué importa. Orienta al asistente; no es fuente."
                  onChange={(e) => setContext(e.target.value)} />
      </label>
      <fieldset>
        <legend>Documentos del proyecto ({selected.length})</legend>
        {docs.length === 0 && <p className="muted">No hay documentos publicados todavía.</p>}
        {docs.length > 0 && (
          <label className="check select-all">
            <input type="checkbox" checked={allSelected}
                   ref={(el) => { if (el) el.indeterminate = selected.length > 0 && !allSelected; }}
                   onChange={toggleAll} />
            <strong>Todos</strong> <span className="muted">({docs.length})</span>
          </label>
        )}
        {docs.map((d) => (
          <label key={d.doc_id} className="check">
            <input type="checkbox" checked={selected.includes(d.doc_id)} onChange={() => toggle(d.doc_id)} />
            {d.title} <span className="muted">{d.doc_id}</span>
          </label>
        ))}
      </fieldset>
      <div className="row">
        <button className="primary" disabled={busy || !name.trim() || selected.length === 0}>{submitLabel}</button>
        {onCancel && <button type="button" onClick={onCancel}>Cancelar</button>}
      </div>
      {error && <p className="error">{error}</p>}
    </form>
  );
}
