import type React from "react";
import { describeLocator, type Citation } from "../api";
import type { ViewerTarget } from "./SourceViewer";

const CHUNK_RE = /\[(DOC-\d{6,}@v\d+#c\d{4,})\]/g;

/** Texto de la respuesta con cada `[chunk_id]` convertido en un chip numerado clicable. */
export function Answer({ text, citations, unsupported, onOpen }: {
  text: string;
  citations: Citation[];
  unsupported: string[];
  onOpen: (t: ViewerTarget) => void;
}) {
  const byId = new Map(citations.map((c, i) => [c.chunk_id, { c, n: i + 1 }]));
  const parts: (string | React.ReactElement)[] = [];
  let last = 0;
  for (const match of text.matchAll(CHUNK_RE)) {
    parts.push(text.slice(last, match.index));
    const id = match[1];
    const found = byId.get(id);
    if (found) {
      const { c, n } = found;
      parts.push(
        <button
          key={`${id}-${match.index}`}
          className={`chip ${c.verification === "verified" ? "" : "chip-warn"}`}
          title={`${c.title} · ${c.section || "—"} · ${describeLocator(c.locator)}`}
          onClick={() => onOpen({ docId: c.doc_id, title: c.title, locator: c.locator, quote: c.quote })}
        >
          {n}
        </button>,
      );
    } else {
      parts.push(
        <span key={`${id}-${match.index}`} className={`chip ${unsupported.includes(id) ? "chip-bad" : ""}`}
              title="Cita no respaldada por la evidencia recuperada">?</span>,
      );
    }
    last = (match.index ?? 0) + match[0].length;
  }
  parts.push(text.slice(last));
  return <div className="answer">{parts}</div>;
}
