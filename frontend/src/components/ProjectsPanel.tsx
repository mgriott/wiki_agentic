import { useEffect, useState } from "react";
import { createProject, listProjects, type Project } from "../api";
import { ProjectForm } from "./ProjectForm";
import { ProjectView } from "./ProjectView";
import type { ViewerTarget } from "./SourceViewer";

/** Lista de proyectos; al abrir uno se muestra su chat con hilos guardados. */
export function ProjectsPanel({ onOpen }: { onOpen: (t: ViewerTarget) => void }) {
  const [projects, setProjects] = useState<Project[]>([]);
  const [current, setCurrent] = useState<Project | null>(null);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = () => listProjects().then(setProjects).catch((e) => setError(String(e)));
  useEffect(() => { refresh(); }, []);

  if (current) {
    return (
      <ProjectView
        project={current}
        onOpen={onOpen}
        onClose={() => { setCurrent(null); refresh(); }}
        onChanged={(p) => { setCurrent(p); refresh(); }}
      />
    );
  }

  if (creating) {
    return (
      <section className="project">
        <h2>Nuevo proyecto</h2>
        <ProjectForm
          submitLabel="Crear proyecto"
          onCancel={() => setCreating(false)}
          onSubmit={async (input) => {
            const created = await createProject(input);
            setCreating(false);
            await refresh();
            setCurrent(created);
          }}
        />
      </section>
    );
  }

  return (
    <section className="projects">
      <div className="row between">
        <h2>Proyectos</h2>
        <button className="primary" onClick={() => setCreating(true)}>Nuevo proyecto</button>
      </div>
      {error && <p className="error">{error}</p>}
      {projects.length === 0 && (
        <p className="muted">
          Crea un proyecto con un tema, un contexto y los documentos que el asistente puede consultar.
          Dentro de cada proyecto tendrás un chat con hilos guardados.
        </p>
      )}
      <ul className="project-cards">
        {projects.map((p) => (
          <li key={p.id}>
            <button className="card" onClick={() => setCurrent(p)}>
              <strong>{p.name}</strong>
              <span className="muted">{p.topic || "Sin tema"}</span>
              <span className="pill">{p.doc_ids.length} documento(s)</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
