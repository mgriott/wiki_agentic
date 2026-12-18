import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { streamChat, type SavedTurn } from "../api";
import { ChatPanel, fromSaved } from "./ChatPanel";
import { PoliciesPanel } from "./PoliciesPanel";
import { ProjectForm } from "./ProjectForm";

type Handler = (url: string, init?: RequestInit) => unknown;

function stubFetch(handler: Handler) {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    const body = handler(url, init);
    return body instanceof Response ? body : new Response(JSON.stringify(body), { status: 200 });
  }));
  return calls;
}

afterEach(() => {
  cleanup(); // sin `globals`, testing-library no limpia el DOM solo
  vi.unstubAllGlobals();
});

const RULES = [
  { id: "only-wiki", title: "Solo la wiki", description: "No busca fuera.", enforcement: "prompt" },
];

describe("PoliciesPanel", () => {
  it("muestra las reglas fijas y apaga el guardarraíl de citas", async () => {
    const calls = stubFetch((url, init) => {
      if (url.endsWith("/policies/fixed")) return RULES;
      if (url.endsWith("/settings/guardrails")) {
        return init?.method === "PUT" ? { strict_citations: false } : { strict_citations: true };
      }
      return [];
    });
    render(<PoliciesPanel />);
    expect(await screen.findByText("Solo la wiki")).toBeTruthy();
    const toggle = screen.getByLabelText(/Bloquear respuestas sin citas válidas/) as HTMLInputElement;
    await waitFor(() => expect(toggle.checked).toBe(true));
    fireEvent.click(toggle);
    await waitFor(() => expect(toggle.checked).toBe(false));
    const put = calls.find((c) => c.init?.method === "PUT");
    expect(JSON.parse(put?.init?.body as string)).toEqual({ strict_citations: false });
  });

  it("crea una política global", async () => {
    const calls = stubFetch((url, init) => {
      if (url.endsWith("/policies/fixed")) return [];
      if (url.endsWith("/settings/guardrails")) return { strict_citations: true };
      if (init?.method === "POST") return { id: "POL-1" };
      return [];
    });
    render(<PoliciesPanel />);
    fireEvent.change(await screen.findByPlaceholderText(/Título/), { target: { value: "Tono" } });
    fireEvent.change(screen.getByPlaceholderText(/Instrucción/), { target: { value: "Formal" } });
    fireEvent.click(screen.getByText("Agregar política"));
    await waitFor(() => expect(calls.some((c) => c.init?.method === "POST")).toBe(true));
    const post = calls.find((c) => c.init?.method === "POST");
    expect(JSON.parse(post?.init?.body as string)).toMatchObject({ scope: "global", title: "Tono", text: "Formal" });
  });
});

describe("ProjectForm", () => {
  const docs = [
    { doc_id: "DOC-000001", title: "Informe", publication_status: "published" },
    { doc_id: "DOC-000002", title: "Borrador", publication_status: "quarantined" },
  ];

  it("exige nombre y al menos un documento publicado", async () => {
    stubFetch(() => docs);
    const onSubmit = vi.fn(async () => {});
    render(<ProjectForm submitLabel="Crear proyecto" onSubmit={onSubmit} />);
    expect(await screen.findByText("Informe")).toBeTruthy();
    expect(screen.queryByText("Borrador")).toBeNull(); // solo publicados
    const submit = screen.getByText("Crear proyecto") as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/Nombre/), { target: { value: "Finanzas" } });
    expect(submit.disabled).toBe(true); // falta un documento
    fireEvent.click(screen.getByLabelText(/Informe/));
    expect(submit.disabled).toBe(false);
    fireEvent.click(submit);
    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith({ name: "Finanzas", topic: "", context: "", doc_ids: ["DOC-000001"] }));
  });

  it("la casilla «Todos» marca y desmarca todos los documentos publicados", async () => {
    stubFetch(() => [...docs, { doc_id: "DOC-000003", title: "Manual", publication_status: "published" }]);
    const onSubmit = vi.fn(async () => {});
    render(<ProjectForm submitLabel="Crear proyecto" onSubmit={onSubmit} />);
    const all = (await screen.findByLabelText(/Todos/)) as HTMLInputElement;
    fireEvent.change(screen.getByLabelText(/Nombre/), { target: { value: "Todo" } });
    fireEvent.click(all);
    expect(all.checked).toBe(true);
    expect((screen.getByLabelText(/Informe/) as HTMLInputElement).checked).toBe(true);
    expect((screen.getByLabelText(/Manual/) as HTMLInputElement).checked).toBe(true);
    fireEvent.click(screen.getByLabelText(/Informe/)); // uno menos: «Todos» queda parcial
    expect(all.checked).toBe(false);
    fireEvent.click(all);
    fireEvent.click(screen.getByText("Crear proyecto"));
    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith({
        name: "Todo", topic: "", context: "", doc_ids: ["DOC-000001", "DOC-000003"],
      }));
  });
});

describe("chat de proyecto", () => {
  it("envía la pregunta al chat del proyecto", async () => {
    const calls = stubFetch(() => new Response('event: final\ndata: {"answer":"x"}\n\n', { status: 200 }));
    const events = [];
    for await (const ev of streamChat("¿hola?", "THR-1", undefined, false, "PRJ-1")) events.push(ev);
    expect(calls[0].url).toBe("/api/v1/workspaces/default/projects/PRJ-1/chat");
    expect(JSON.parse(calls[0].init?.body as string)).toMatchObject({ message: "¿hola?", thread_id: "THR-1" });
    expect(events[0]).toMatchObject({ type: "final", answer: "x" });
  });

  const saved: SavedTurn = {
    seq: 1, question: "¿Cuánto?", answer: "1250 millones [DOC-000001@v1#c0000].",
    citations: [{
      chunk_id: "DOC-000001@v1#c0000", doc_id: "DOC-000001", title: "Informe", section: "",
      locator: { kind: "pages", pages: [1] }, verification: "verified", quote: "q",
    }],
    warnings: [], evidence_insufficient: false, created_at: "2026-12-18T00:00:00Z",
  };

  it("reabre un hilo con sus citas y permite guardar la respuesta como nota", () => {
    const onSaveNote = vi.fn();
    render(<ChatPanel onOpen={() => {}} projectId="PRJ-1" threadId="THR-1"
                      initialTurns={[fromSaved("THR-1", saved)]} onSaveNote={onSaveNote} />);
    expect(screen.getByText("¿Cuánto?")).toBeTruthy();
    expect(screen.getByTitle(/Informe/)).toBeTruthy(); // chip de la cita
    fireEvent.click(screen.getByText("Guardar como nota"));
    expect(onSaveNote).toHaveBeenCalledWith(saved.answer, "THR-1");
    expect(screen.queryByText("Nueva conversación")).toBeNull(); // los hilos se manejan en el proyecto
  });

  it("no ofrece guardar como nota una respuesta sin evidencia", () => {
    const turn = fromSaved("THR-1", { ...saved, evidence_insufficient: true, citations: [] });
    render(<ChatPanel onOpen={() => {}} projectId="PRJ-1" initialTurns={[turn]} onSaveNote={() => {}} />);
    expect(screen.queryByText("Guardar como nota")).toBeNull();
  });
});
