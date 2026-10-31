import type { DebugEvent, DebugMessage } from "../api";

/** Vista de depuración de un turno: lo que entró y salió del LLM y de cada herramienta. */
export function DebugPanel({ events, traceFile }: { events: DebugEvent[]; traceFile?: string | null }) {
  let llmCall = 0;
  const truncations = events.filter(
    (e) => e.type === "debug_tool_result" && e.raw_chars !== e.sent_chars,
  ).length;
  return (
    <details className="debug">
      <summary>
        Depuración ({events.length} eventos{truncations ? `, ✂️ ${truncations} recortes` : ""})
      </summary>
      <ol className="debug-steps">
        {events.map((ev, i) => {
          switch (ev.type) {
            case "debug_run_config": {
              const { type: _type, ...config } = ev;
              return (
                <li key={i} className="debug-config">
                  ⚙️ {Object.entries(config).map(([k, v]) => `${k}=${v ?? "—"}`).join(" · ")}
                </li>
              );
            }
            case "debug_llm_input": {
              llmCall += 1;
              const over = ev.context_window != null && ev.est_tokens > ev.context_window;
              return (
                <li key={i}>
                  <details>
                    <summary>
                      ▶ Entrada al LLM #{llmCall}: {ev.messages.length} mensajes, {ev.chars} car.
                      (≈{ev.est_tokens} tokens{ev.context_window ? ` de ${ev.context_window}` : ""})
                      {over && <span className="pill bad-pill">excede la ventana</span>}
                    </summary>
                    {ev.messages.map((m, j) => <MessageView key={j} message={m} />)}
                  </details>
                </li>
              );
            }
            case "debug_llm_output":
              return (
                <li key={i}>
                  ◀ Salida del LLM
                  <MessageView message={ev.message} />
                </li>
              );
            case "debug_tool_result": {
              const cut = ev.raw_chars !== ev.sent_chars;
              return (
                <li key={i}>
                  <details>
                    <summary>
                      🔧 <code>{ev.name}</code> {JSON.stringify(ev.args)}: {ev.raw_chars} → {ev.sent_chars} car.
                      {cut && <span className="pill warn-pill">✂️ recortado</span>}
                    </summary>
                    {ev.dropped_chunk_ids.length > 0 && (
                      <p className="warn">Fragmentos que el LLM no vio: {ev.dropped_chunk_ids.join(", ")}</p>
                    )}
                    <pre>{pretty(ev.content)}</pre>
                  </details>
                </li>
              );
            }
            case "retry":
              return <li key={i} className="warn">↻ Reintento: {ev.reason}</li>;
            default:
              return null;
          }
        })}
      </ol>
      {traceFile && <p className="muted">Volcado completo: <code>{traceFile}</code></p>}
    </details>
  );
}

function MessageView({ message }: { message: DebugMessage }) {
  return (
    <div className="debug-message">
      <span className="pill">{message.role}{message.name ? `:${message.name}` : ""}</span>
      {message.content && <pre>{message.content}</pre>}
      {message.tool_calls?.map((c, k) => (
        <div key={k}>→ <code>{c.name}</code> {JSON.stringify(c.args)}</div>
      ))}
    </div>
  );
}

function pretty(content: string): string {
  try {
    return JSON.stringify(JSON.parse(content), null, 2);
  } catch {
    return content;
  }
}
