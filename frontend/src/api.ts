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
  projectId: string | null = null,
): AsyncGenerator<ChatStreamEvent> {
  const base = `${BASE}/workspaces/${WORKSPACE}`;
  const response = await fetch(projectId ? `${base}/projects/${projectId}/chat` : `${base}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify({ message, thread_id: threadId, debug }),
    signal,
  });
  if (!response.ok) throw new Error(`${response.status}: ${(await response.text()) || response.statusText}`);
  for await (const { event, data } of readSse(response)) {
    yield { type: event, ...JSON.parse(data) } as ChatStreamEvent;
  }
}

// ------------------------------------------------------------ proyectos (ADR-038/039/040)

export interface Project {
  id: string;
  workspace_id: string;
  name: string;
  topic: string;
  context: string;
  doc_ids: string[];
  created_at: string;
  updated_at: string;
}

export interface ProjectInput {
  name: string;
  topic: string;
  context: string;
  doc_ids: string[];
}

export interface ThreadInfo {
  thread_id: string;
  project_id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface SavedTurn {
  seq: number;
  question: string;
  answer: string;
  citations: Citation[];
  warnings: string[];
  evidence_insufficient: boolean;
  created_at: string;
}

export interface Note {
  id: string;
  project_id: string;
  text: string;
  source_thread: string | null;
  created_at: string;
}

export interface Policy {
  id: string;
  scope: "global" | "project";
  project_id: string | null;
  title: string;
  text: string;
  enabled: boolean;
  created_at: string;
}

export interface FixedRule {
  id: string;
  title: string;
  description: string;
  enforcement: string;
}

const WS = `${BASE}/workspaces/${WORKSPACE}`;
const JSON_HEADERS = { "Content-Type": "application/json" };
const send = (method: string, url: string, body?: unknown): Promise<Response> =>
  fetch(url, { method, headers: JSON_HEADERS, body: body === undefined ? undefined : JSON.stringify(body) });
const ok = async (response: Response): Promise<void> => {
  if (!response.ok) await json(response); // lanza con el detalle del servidor
};

export const listProjects = async (): Promise<Project[]> => json(await fetch(`${WS}/projects`));
export const createProject = async (input: ProjectInput): Promise<Project> =>
  json(await send("POST", `${WS}/projects`, input));
export const updateProject = async (id: string, patch: Partial<ProjectInput>): Promise<Project> =>
  json(await send("PATCH", `${WS}/projects/${id}`, patch));
export const deleteProject = async (id: string): Promise<void> =>
  ok(await send("DELETE", `${WS}/projects/${id}`));

export const listThreads = async (projectId: string): Promise<ThreadInfo[]> =>
  json(await fetch(`${WS}/projects/${projectId}/threads`));
export const getThread = async (
  projectId: string, threadId: string,
): Promise<{ thread: ThreadInfo; turns: SavedTurn[] }> =>
  json(await fetch(`${WS}/projects/${projectId}/threads/${threadId}`));
export const renameThread = async (projectId: string, threadId: string, title: string): Promise<ThreadInfo> =>
  json(await send("PATCH", `${WS}/projects/${projectId}/threads/${threadId}`, { title }));
export const deleteThread = async (projectId: string, threadId: string): Promise<void> =>
  ok(await send("DELETE", `${WS}/projects/${projectId}/threads/${threadId}`));

export const listNotes = async (projectId: string): Promise<Note[]> =>
  json(await fetch(`${WS}/projects/${projectId}/notes`));
export const addNote = async (projectId: string, text: string, sourceThread: string | null = null): Promise<Note> =>
  json(await send("POST", `${WS}/projects/${projectId}/notes`, { text, source_thread: sourceThread }));
export const deleteNote = async (projectId: string, noteId: string): Promise<void> =>
  ok(await send("DELETE", `${WS}/projects/${projectId}/notes/${noteId}`));

export const listFixedRules = async (): Promise<FixedRule[]> => json(await fetch(`${BASE}/policies/fixed`));
export const listPolicies = async (projectId: string | null = null): Promise<Policy[]> =>
  json(await fetch(projectId ? `${BASE}/policies?scope=project&project_id=${projectId}` : `${BASE}/policies`));
export const addPolicy = async (
  title: string, text: string, projectId: string | null = null,
): Promise<Policy> =>
  json(await send("POST", `${BASE}/policies`, {
    scope: projectId ? "project" : "global", project_id: projectId, title, text,
  }));
export const updatePolicy = async (
  id: string, patch: Partial<Pick<Policy, "title" | "text" | "enabled">>,
): Promise<Policy> => json(await send("PATCH", `${BASE}/policies/${id}`, patch));
export const deletePolicy = async (id: string): Promise<void> =>
  ok(await send("DELETE", `${BASE}/policies/${id}`));

export const getGuardrails = async (): Promise<{ strict_citations: boolean }> =>
  json(await fetch(`${BASE}/settings/guardrails`));
export const setGuardrails = async (strict: boolean): Promise<{ strict_citations: boolean }> =>
  json(await send("PUT", `${BASE}/settings/guardrails`, { strict_citations: strict }));
