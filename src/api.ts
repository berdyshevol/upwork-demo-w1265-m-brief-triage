// Typed client for the FastAPI backend (same origin, /api/*).

export type Decision = "undecided" | "follow_up" | "pass";
export type RunStatus = "running" | "done" | "failed";

export interface Session {
  workspace: string;
  import_key: string;
  brief_count: number;
  shared_model: boolean;
}

export interface BriefRow {
  external_id: string;
  title: string;
  client_label: string;
  received_at: string;
  revision: number;
  import_count: number;
  decision: Decision;
  run_status: RunStatus | null;
  run_revision: number | null;
  match_count: number;
}

export interface Brief {
  external_id: string;
  title: string;
  client_label: string;
  received_at: string;
  budget: string;
  deadline: string;
  description: string;
  revision: number;
  created_at: string;
  updated_at: string;
}

export interface Question {
  id: string;
  text: string;
  origin: "agent" | "reviewer";
  edited: boolean;
}

export interface Review {
  decision: Decision;
  questions: Question[];
  note: string;
  updated_at: string;
}

export interface ImportEvent {
  source: string;
  outcome: "created" | "updated" | "unchanged";
  revision: number;
  at: string;
}

export interface Match {
  project_id: string;
  title: string;
  score: number | null;
  covered: string[];
  explanation: string;
  records: { label: string; url: string }[];
}

export interface RunResult {
  requirements: { text: string; capability: string }[];
  matches: Match[];
  no_match_reason: string | null;
  questions: string[];
}

export interface TraceStep {
  kind: "tool" | "llm" | "step" | "error";
  name: string;
  by: string;
  args: Record<string, unknown>;
  result: string | string[];
}

export interface Run {
  id: number;
  attempt: number;
  brief_revision: number;
  status: RunStatus;
  engine: "rules" | "shared-model" | "byok";
  engine_note: string;
  simulate_timeout: boolean;
  result: RunResult | null;
  trace: TraceStep[];
  error: string | null;
  retry_of: number | null;
  started_at: string;
  finished_at: string | null;
}

export interface BriefDetail {
  brief: Brief;
  review: Review;
  imports: ImportEvent[];
  runs: Run[];
}

export interface ImportReport {
  source: string;
  created: number;
  updated: number;
  unchanged: number;
  rejected: number;
  results: { row: number; external_id: string; outcome: string; revision?: number; error?: string }[];
}

export interface Project {
  id: string;
  title: string;
  sector: string;
  year: number;
  summary: string;
  capabilities: string[];
  stack: string[];
  highlights: { text: string; caps: string[] }[];
  records: { label: string; anchor: string }[];
  effort: string;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, { credentials: "same-origin", ...init });
  if (!res.ok) {
    let msg = `${res.status}`;
    try {
      const body = await res.json();
      msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body);
    } catch {
      /* keep status text */
    }
    throw new ApiError(res.status, msg);
  }
  return res.json() as Promise<T>;
}

const json = (body: unknown, method = "POST", headers: Record<string, string> = {}): RequestInit => ({
  method,
  headers: { "content-type": "application/json", ...headers },
  body: JSON.stringify(body),
});

export const api = {
  session: () => call<Session>("/api/session"),
  reset: () => call<{ ok: boolean }>("/api/reset", { method: "POST" }),
  briefs: () => call<BriefRow[]>("/api/briefs"),
  brief: (id: string) => call<BriefDetail>(`/api/briefs/${encodeURIComponent(id)}`),
  importSample: (variant: "v1" | "v2") => call<ImportReport>(`/api/import/sample?variant=${variant}`, { method: "POST" }),
  importCsv: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return call<ImportReport>("/api/import/csv", { method: "POST", body: fd });
  },
  importRest: (body: unknown, key: string) => call<ImportReport>("/api/briefs", json(body, "POST", { "X-Import-Key": key })),
  saveReview: (id: string, review: Pick<Review, "decision" | "questions" | "note">) =>
    // keepalive: a save started while the tab closes still reaches the server
    call<Review>(`/api/briefs/${encodeURIComponent(id)}/review`, { ...json(review, "PUT"), keepalive: true }),
  startRun: (id: string, opts: { engine: "auto" | "rules"; simulate_timeout: boolean; retry_of?: number | null }, byok?: { key: string; model?: string }) =>
    call<Run>(`/api/briefs/${encodeURIComponent(id)}/runs`, json(opts, "POST", byok?.key
      ? { "X-Model-Key": byok.key, ...(byok.model ? { "X-Model-Id": byok.model } : {}) }
      : {})),
  advance: (runId: number) => call<Run>(`/api/runs/${runId}/advance`, { method: "POST" }),
  projects: () => call<Project[]>("/api/projects"),
};
