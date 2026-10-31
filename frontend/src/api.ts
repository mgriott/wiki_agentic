/** Cliente de la API `/api/v1` (contrato §19). */

import { readSse } from "./sse";

export const WORKSPACE = "default";
const BASE = "/api/v1";

export type JobState =
  | "RECEIVED" | "EXTRACTED" | "NORMALIZED" | "VALIDATED" | "NEEDS_REVIEW" | "CHUNKED"
  | "INDEXED" | "PUBLISHED" | "DUPLICATE" | "REJECTED" | "FAILED" | "QUARANTINED";

export const TERMINAL: JobState[] = ["PUBLISHED", "DUPLICATE", "REJECTED", "FAILED", "QUARANTINED"];
export const PIPELINE: JobState[] = [
  "RECEIVED", "EXTRACTED", "NORMALIZED", "VALIDATED", "CHUNKED", "INDEXED", "PUBLISHED",
];

export interface Locator {
  kind: "pages" | "sheets" | "slides" | "section";
  pages?: number[];
  sheets?: string[];
  slides?: number[];
}

export interface JobEvent {
  ts: string;
  state: JobState;
  message: string;
  data: Record<string, unknown>;
}

export interface Job {
  job_id: string;
  workspace_id: string;
  state: JobState;
  doc_id: string | null;
  original_name: string;
  attempts: number;
  error: string | null;
  created_at: string;
  updated_at: string;
}

export interface FidelityReport {
  outcome: "passed" | "needs_review" | "not_verifiable";
  token_coverage: number | null;
  numeric_coverage: number | null;
  low_coverage_units: string[];
  missing_terms_sample: string[];
  missing_numbers_sample: string[];
  reference_tool: string | null;
}

export interface ValidationReport {
  decision: "pass" | "review" | "quarantine";
  verification: "verified" | "unverified";
  reasons: string[];
  fidelity: FidelityReport;
  structural: { stats: Record<string, number>; errors: string[]; warnings: string[] };
}

export interface JobDetail extends Job {
  events: JobEvent[];
  validation_report: ValidationReport | null;
}

export interface DocumentItem {
  doc_id: string;
  title: string;
  publication_status: string;
  source_format: string | null;
  verification: string | null;
  published_at: string | null;
  chunk_count: number | null;
}

export interface Citation {
  chunk_id: string;
  doc_id: string;
  title: string;
  section: string;
  locator: Locator;
  verification: "verified" | "unverified";
  quote: string;
}

export interface TraceStep {
  tool: string;
  args: Record<string, unknown>;
  status: string;
  evidence: number;
}

export interface ChatFinal {
  thread_id: string;
  answer: string;
  citations: Citation[];
  unsupported_citations: string[];
  evidence_insufficient: boolean;
  warnings: string[];
  trace: TraceStep[];
  trace_file?: string | null;
}

/** Mensaje tal como lo recibió o lo emitió el LLM (modo depuración, ADR-018). */
export interface DebugMessage {
  role: string;
  content: string;
  name?: string;
  tool_calls?: { name: string; args: Record<string, unknown> }[];
}

export type DebugEvent =
  | { type: "debug_run_config"; [key: string]: unknown }
  | { type: "debug_llm_input"; chars: number; est_tokens: number; context_window: number | null;
      messages: DebugMessage[] }
  | { type: "debug_llm_output"; message: DebugMessage }
  | { type: "debug_tool_result"; name: string; args: Record<string, unknown>; raw_chars: number;
      sent_chars: number; dropped_chunk_ids: string[]; content: string }
  | { type: "retry"; reason: string };

export const isDebugEvent = (ev: { type: string }): ev is DebugEvent =>
  ev.type.startsWith("debug_") || ev.type === "retry";

export type ChatStreamEvent =
  | { type: "thread"; thread_id: string }
  | { type: "node"; node: string }
  | { type: "tool_call"; name: string; args: Record<string, unknown> }
  | { type: "tool_result"; name: string; status: string; evidence: number }
  | { type: "token"; text: string }
  | ({ type: "final" } & ChatFinal)
  | { type: "error"; message: string }
  | DebugEvent;

async function json<T>(response: Response): Promise<T> {
  if (!response.ok) {
    let detail = response.statusText;
    try {
      detail = (await response.json()).detail ?? detail;
    } catch {
      /* respuesta sin JSON */
    }
    throw new Error(`${response.status}: ${detail}`);
  }
  return response.json() as Promise<T>;
}

export async function uploadDocument(file: File): Promise<{ job_id: string }> {
  const form = new FormData();
  form.append("file", file);
  return json(await fetch(`${BASE}/workspaces/${WORKSPACE}/documents`, { method: "POST", body: form }));
}

export const listJobs = async (): Promise<Job[]> =>
  json(await fetch(`${BASE}/workspaces/${WORKSPACE}/jobs?limit=30`));

export const getJob = async (jobId: string): Promise<JobDetail> =>
  json(await fetch(`${BASE}/jobs/${jobId}`));

export const listDocuments = async (): Promise<DocumentItem[]> =>
  json(await fetch(`${BASE}/workspaces/${WORKSPACE}/documents`));

export const getMarkdown = async (docId: string): Promise<string> => {
  const response = await fetch(`${BASE}/documents/${docId}/markdown`);
  if (!response.ok) throw new Error(`${response.status}`);
  return response.text();
};

export async function reviewJob(
  jobId: string, decision: "approve" | "reject", reviewer: string, notes: string,
): Promise<Job> {
  return json(await fetch(`${BASE}/jobs/${jobId}/review`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ decision, reviewer, notes }),
  }));
}

export const retryJob = async (jobId: string): Promise<Job> =>
  json(await fetch(`${BASE}/jobs/${jobId}/retry`, { method: "POST" }));

/** URL del original; para PDF, el visor del navegador abre en la página indicada. */
export function sourceUrl(docId: string, locator?: Locator): string {
  const page = locator?.kind === "pages" && locator.pages?.length ? `#page=${locator.pages[0]}` : "";
  return `${BASE}/documents/${docId}/source${page}`;
}

export function describeLocator(locator: Locator): string {
  switch (locator.kind) {
    case "pages": return `pág. ${locator.pages?.join(", ")}`;
    case "sheets": return `hoja ${locator.sheets?.join(", ")}`;
    case "slides": return `diap. ${locator.slides?.join(", ")}`;
    default: return "sección";
  }
}

export function subscribeJob(jobId: string, onEvent: (e: JobEvent) => void, onEnd: () => void): () => void {
  const source = new EventSource(`${BASE}/jobs/${jobId}/events`);
  source.addEventListener("job", (msg) => onEvent(JSON.parse((msg as MessageEvent).data)));
  source.addEventListener("end", () => {
    source.close();
    onEnd();
  });
  source.onerror = () => {
    source.close();
    onEnd();
  };
  return () => source.close();
}

export async function* streamChat(
  message: string, threadId: string | null, signal?: AbortSignal, debug = false,
): AsyncGenerator<ChatStreamEvent> {
  const response = await fetch(`${BASE}/workspaces/${WORKSPACE}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify({ message, thread_id: threadId, debug }),
    signal,
  });
  if (!response.ok) throw new Error(`${response.status}: ${response.statusText}`);
  for await (const { event, data } of readSse(response)) {
    yield { type: event, ...JSON.parse(data) } as ChatStreamEvent;
  }
}
