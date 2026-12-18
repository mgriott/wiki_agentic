import { useRef, useState } from "react";
import {
  describeLocator, isDebugEvent, streamChat, type ChatFinal, type DebugEvent, type SavedTurn,
} from "../api";
import { Answer } from "./Answer";
import { DebugPanel } from "./DebugPanel";
import type { ViewerTarget } from "./SourceViewer";

export interface Turn {
  question: string;
  status: string[];
  draft: string;
  final: ChatFinal | null;
  error: string | null;
  debug: DebugEvent[];
}

const DEBUG_KEY = "wiki.chat.debug";

/** Un turno guardado en un proyecto, listo para mostrarse con sus citas clicables. */
export function fromSaved(threadId: string, t: SavedTurn): Turn {
  return {
    question: t.question, status: [], draft: "", error: null, debug: [],
    final: {
      thread_id: threadId, answer: t.answer, citations: t.citations, unsupported_citations: [],
      evidence_insufficient: t.evidence_insufficient, warnings: t.warnings, trace: [],
    },
  };
}

function readDebugPreference(): boolean {
  try {
    return localStorage.getItem(DEBUG_KEY) === "1";
  } catch {
    return false;
  }
}

const NODE_LABEL: Record<string, string> = {
  prepare: "Preparando", prefetch: "Buscando en la wiki y leyendo fragmentos",
  agent: "Pensando (el modelo local puede tardar unos minutos)", tools: "Consultando la wiki",
  verify_citations: "Verificando citas", finalize: "Redactando", retrieve_only: "Buscando",
  force_answer: "Cerrando con la evidencia reunida", respond_empty: "Sin documentos",
};

interface ChatPanelProps {
  onOpen: (t: ViewerTarget) => void;
  /** Chat de un proyecto: la búsqueda se limita a sus documentos y los turnos se guardan. */
  projectId?: string | null;
  threadId?: string | null;
  initialTurns?: Turn[];
  onThreadCreated?: (threadId: string) => void;
  onTurnDone?: () => void;
  onSaveNote?: (text: string, threadId: string | null) => void;
}

export function ChatPanel({
  onOpen, projectId = null, threadId = null, initialTurns = [], onThreadCreated, onTurnDone, onSaveNote,
}: ChatPanelProps) {
  const [turns, setTurns] = useState<Turn[]>(initialTurns);
  const [question, setQuestion] = useState("");
  const [thread, setThread] = useState<string | null>(threadId);
  const [busy, setBusy] = useState(false);
  const [debug, setDebug] = useState(readDebugPreference);
  const abort = useRef<AbortController | null>(null);

  const update = (fn: (t: Turn) => Turn) =>
    setTurns((prev) => [...prev.slice(0, -1), fn(prev[prev.length - 1])]);

  async function ask() {
    const q = question.trim();
    if (!q || busy) return;
    setQuestion("");
    setBusy(true);
    setTurns((prev) => [...prev, { question: q, status: [], draft: "", final: null, error: null, debug: [] }]);
    abort.current = new AbortController();
    try {
      for await (const ev of streamChat(q, thread, abort.current.signal, debug, projectId)) {
        if (isDebugEvent(ev)) {
          update((t) => ({ ...t, debug: [...t.debug, ev] }));
          continue;
        }
        switch (ev.type) {
          case "thread":
            if (ev.thread_id !== thread) onThreadCreated?.(ev.thread_id);
            setThread(ev.thread_id);
            break;
          case "node": update((t) => ({ ...t, status: [...t.status, NODE_LABEL[ev.node] ?? ev.node] })); break;
          case "tool_call": update((t) => ({ ...t, status: [...t.status, `🔎 ${ev.name}(${JSON.stringify(ev.args)})`] })); break;
          case "token": update((t) => ({ ...t, draft: t.draft + ev.text })); break;
          case "final": update((t) => ({ ...t, final: ev })); break;
          case "error": update((t) => ({ ...t, error: ev.message })); break;
        }
      }
    } catch (e) {
      update((t) => ({ ...t, error: String(e) }));
    } finally {
      setBusy(false);
      onTurnDone?.();
    }
  }

  function toggleDebug(value: boolean) {
    setDebug(value);
    try {
      localStorage.setItem(DEBUG_KEY, value ? "1" : "0");
    } catch {
      /* almacenamiento no disponible: la preferencia dura solo esta sesión */
    }
  }

  function reset() {
    abort.current?.abort();
    setTurns([]);
    setThread(null);
  }

  return (
    <section className="chat">
      <div className="chat-log">
        {turns.length === 0 && (
          <p className="muted">
            {projectId
              ? "Pregunta sobre los documentos de este proyecto. Cada afirmación llega con su cita."
              : "Pregunta sobre los documentos publicados. Cada afirmación llega con su cita."}
          </p>
        )}
        {turns.map((turn, i) => (
          <div key={i} className="turn">
            <div className="bubble user">{turn.question}</div>
            <div className="bubble bot">
              {turn.final ? (
                <>
                  <Answer text={turn.final.answer} citations={turn.final.citations}
                          unsupported={turn.final.unsupported_citations} onOpen={onOpen} />
                  {turn.final.warnings.map((w) => <p key={w} className="warn">⚠️ {w}</p>)}
                  {onSaveNote && !turn.final.evidence_insufficient && (
                    <button className="link save-note"
                            onClick={() => onSaveNote(turn.final?.answer ?? "", thread)}>
                      Guardar como nota
                    </button>
                  )}
                  {turn.final.citations.length > 0 && (
                    <ol className="sources">
                      {turn.final.citations.map((c) => (
                        <li key={c.chunk_id}>
                          <button className="link" onClick={() => onOpen({ docId: c.doc_id, title: c.title, locator: c.locator, quote: c.quote })}>
                            {c.title}
                          </button>{" "}
                          <span className="muted">{c.section || "—"} · {describeLocator(c.locator)}</span>
                          {c.verification !== "verified" && <span className="pill warn-pill">sin verificar</span>}
                        </li>
                      ))}
                    </ol>
                  )}
                  {turn.final.trace.length > 0 && (
                    <details className="trace">
                      <summary>Cómo lo encontré ({turn.final.trace.length} pasos)</summary>
                      <ul>
                        {turn.final.trace.map((s, j) => (
                          <li key={j}><code>{s.tool}</code> {JSON.stringify(s.args)} → {s.status} ({s.evidence} fragmentos)</li>
                        ))}
                      </ul>
                    </details>
                  )}
                </>
              ) : (
                <>
                  {turn.draft && <div className="answer">{turn.draft}</div>}
                  <p className="muted">{turn.status.at(-1) ?? "…"}</p>
                </>
              )}
              {turn.debug.length > 0 && <DebugPanel events={turn.debug} traceFile={turn.final?.trace_file} />}
              {turn.error && <p className="error">{turn.error}</p>}
            </div>
          </div>
        ))}
      </div>
      <form className="chat-input" onSubmit={(e) => { e.preventDefault(); ask(); }}>
        <textarea
          value={question}
          placeholder="Escribe tu pregunta…"
          rows={2}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(); } }}
        />
        <button className="primary" disabled={busy || !question.trim()}>{busy ? "…" : "Preguntar"}</button>
        {!projectId && <button type="button" onClick={reset} disabled={busy}>Nueva conversación</button>}
        <label className="debug-toggle" title="Muestra lo que entra y sale del LLM en cada paso">
          <input type="checkbox" checked={debug} onChange={(e) => toggleDebug(e.target.checked)} /> Depuración
        </label>
      </form>
    </section>
  );
}
