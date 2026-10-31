import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { DebugEvent } from "../api";
import { isDebugEvent } from "../api";
import { DebugPanel } from "./DebugPanel";

const events: DebugEvent[] = [
  { type: "debug_run_config", provider: "ollama", model: "qwen3-4b-8k", context_window: 100 },
  {
    type: "debug_llm_input", chars: 700, est_tokens: 200, context_window: 100,
    messages: [{ role: "system", content: "Eres el asistente" }, { role: "human", content: "¿Margen?" }],
  },
  {
    type: "debug_tool_result", name: "get_section", args: { section_id: "s0001" },
    raw_chars: 88360, sent_chars: 3071, dropped_chunk_ids: ["DOC-000001@v1#c0044"],
    content: '{"chunks": []}',
  },
  { type: "debug_llm_output", message: { role: "ai", content: "", tool_calls: [{ name: "read_passage", args: {} }] } },
  { type: "retry", reason: "salida del modelo no interpretable" },
];

describe("DebugPanel", () => {
  it("resume recortes, ventana excedida, fragmentos no vistos y el volcado", () => {
    render(<DebugPanel events={events} traceFile="data/traces/x.jsonl" />);
    expect(screen.getByText(/5 eventos, ✂️ 1 recortes/)).toBeTruthy();
    expect(screen.getByText(/model=qwen3-4b-8k/)).toBeTruthy();
    expect(screen.getByText("excede la ventana")).toBeTruthy();
    expect(screen.getByText(/88360 → 3071 car\./)).toBeTruthy();
    expect(screen.getByText(/no vio: DOC-000001@v1#c0044/)).toBeTruthy();
    expect(screen.getByText(/Reintento/)).toBeTruthy();
    expect(screen.getByText("data/traces/x.jsonl")).toBeTruthy();
    fireEvent.click(screen.getByText(/Entrada al LLM #1/));
    expect(screen.getByText("¿Margen?")).toBeTruthy();
  });

  it("distingue los eventos de depuración del resto", () => {
    expect(isDebugEvent({ type: "debug_llm_input" })).toBe(true);
    expect(isDebugEvent({ type: "retry" })).toBe(true);
    expect(isDebugEvent({ type: "token" })).toBe(false);
  });
});
