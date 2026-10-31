import { useEffect, useState } from "react";
import { describeLocator, getMarkdown, sourceUrl, type Locator } from "../api";

export interface ViewerTarget {
  docId: string;
  title: string;
  locator?: Locator;
  quote?: string;
}

/** Panel lateral: original (PDF en la página citada) o Markdown canónico para el resto. */
export function SourceViewer({ target, onClose }: { target: ViewerTarget; onClose: () => void }) {
  const [mode, setMode] = useState<"original" | "markdown">("original");
  const [markdown, setMarkdown] = useState<string>("");
  const url = sourceUrl(target.docId, target.locator);

  useEffect(() => {
    if (mode === "markdown") getMarkdown(target.docId).then(setMarkdown).catch(() => setMarkdown("—"));
  }, [mode, target.docId]);

  return (
    <aside className="viewer" aria-label="Visor del original">
      <div className="viewer-head">
        <div>
          <strong>{target.title}</strong> <span className="muted">{target.docId}</span>
          {target.locator && <span className="pill">{describeLocator(target.locator)}</span>}
        </div>
        <div className="viewer-actions">
          <button onClick={() => setMode(mode === "original" ? "markdown" : "original")}>
            {mode === "original" ? "Ver Markdown" : "Ver original"}
          </button>
          <a href={url} target="_blank" rel="noreferrer">Abrir ↗</a>
          <button onClick={onClose} aria-label="Cerrar">✕</button>
        </div>
      </div>
      {target.quote && <blockquote className="quote">{target.quote}</blockquote>}
      {mode === "original" ? (
        <iframe key={url} title="original" src={url} className="viewer-frame" />
      ) : (
        <pre className="markdown">{markdown}</pre>
      )}
    </aside>
  );
}
