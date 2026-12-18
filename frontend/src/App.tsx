import { useEffect, useState } from "react";
import { ChatPanel } from "./components/ChatPanel";
import { IngestPanel } from "./components/IngestPanel";
import { PoliciesPanel } from "./components/PoliciesPanel";
import { ProjectsPanel } from "./components/ProjectsPanel";
import { SourceViewer, type ViewerTarget } from "./components/SourceViewer";

type Tab = "ingest" | "projects" | "policies" | "chat";

export function App() {
  const [tab, setTab] = useState<Tab>("ingest");
  const [viewer, setViewer] = useState<ViewerTarget | null>(null);
  const [health, setHealth] = useState<string>("…");

  useEffect(() => {
    fetch("/health")
      .then((r) => r.json())
      .then((h) => setHealth(h.status))
      .catch(() => setHealth("sin conexión"));
  }, []);

  return (
    <div className={`layout ${viewer ? "with-viewer" : ""}`}>
      <header className="topbar">
        <h1>Wiki Agéntica</h1>
        <nav className="tabs" role="tablist">
          <button role="tab" aria-selected={tab === "ingest"} onClick={() => setTab("ingest")}>
            Ingesta
          </button>
          <button role="tab" aria-selected={tab === "projects"} onClick={() => setTab("projects")}>
            Proyectos
          </button>
          <button role="tab" aria-selected={tab === "policies"} onClick={() => setTab("policies")}>
            Políticas
          </button>
          <button role="tab" aria-selected={tab === "chat"} onClick={() => setTab("chat")}>
            Chat
          </button>
        </nav>
        <span className={`health health-${health}`} title="Estado del servicio">● {health}</span>
      </header>
      <main className="content">
        <div hidden={tab !== "ingest"}>
          <IngestPanel onOpen={setViewer} />
        </div>
        <div hidden={tab !== "projects"}>
          <ProjectsPanel onOpen={setViewer} />
        </div>
        <div hidden={tab !== "policies"}>
          <PoliciesPanel />
        </div>
        <div hidden={tab !== "chat"}>
          <ChatPanel onOpen={setViewer} />
        </div>
      </main>
      {viewer && <SourceViewer target={viewer} onClose={() => setViewer(null)} />}
    </div>
  );
}
