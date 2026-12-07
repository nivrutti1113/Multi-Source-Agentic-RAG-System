import type {
  Benchmark60qReport,
  BillingPlan,
  DocumentItem,
  EvalReport,
  RetrievalMode,
  TelemetryData,
  ThreadSummary,
  UserProfile,
} from "./types";

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

const TOKEN_STORAGE_KEY = "aetheris_rag_jwt";
const WORKSPACE_STORAGE_KEY = "multirag_workspace_id";

export function getOrCreateWorkspaceId(): string | null {
  if (typeof window === "undefined") return null;
  // Clear legacy JWT from pre-login-free builds so every browser uses isolated X-Workspace-ID.
  localStorage.removeItem(TOKEN_STORAGE_KEY);
  let id = localStorage.getItem(WORKSPACE_STORAGE_KEY);
  if (!id || !/^[A-Za-z0-9_-]{8,56}$/.test(id)) {
    const raw =
      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? crypto.randomUUID().replace(/-/g, "")
        : `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 14)}`;
    id = raw.slice(0, 32);
    localStorage.setItem(WORKSPACE_STORAGE_KEY, id);
  }
  return id;
}

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setStoredToken(token: string | null): void {
  if (typeof window === "undefined") return;
  if (token) {
    localStorage.setItem(TOKEN_STORAGE_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

async function apiFetch<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const workspaceId = getOrCreateWorkspaceId();
  const headers = new Headers(options.headers || {});
  if (workspaceId) {
    headers.set("X-Workspace-ID", workspaceId);
  }
  if (!(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const errJson = await res.json();
      detail = errJson.detail || detail;
    } catch {
      // ignore JSON parse failure
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export async function registerWorkspace(payload: {
  email: string;
  password: string;
  full_name: string;
  workspace_name: string;
  seed_sample_docs?: boolean;
}): Promise<{ access_token: string; user: UserProfile }> {
  return apiFetch("/api/auth/register", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function loginWorkspace(payload: {
  email: string;
  password: string;
}): Promise<{ access_token: string; user: UserProfile }> {
  return apiFetch("/api/auth/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function fetchMe(): Promise<UserProfile> {
  return apiFetch("/api/auth/me");
}

export async function listThreads(): Promise<ThreadSummary[]> {
  return apiFetch("/api/threads");
}

export async function createThread(title = "New Conversation"): Promise<ThreadSummary> {
  return apiFetch("/api/threads", {
    method: "POST",
    body: JSON.stringify({ title }),
  });
}

export async function fetchThreadMessages(threadId: string): Promise<{
  thread_id: string;
  title: string;
  messages: Array<{ role: "user" | "assistant"; content: string }>;
}> {
  return apiFetch(`/api/threads/${encodeURIComponent(threadId)}/messages`);
}

export async function deleteThread(threadId: string): Promise<void> {
  await apiFetch(`/api/threads/${encodeURIComponent(threadId)}`, {
    method: "DELETE",
  });
}

export async function listDocuments(): Promise<DocumentItem[]> {
  return apiFetch("/api/documents");
}

export async function uploadDocument(file: File): Promise<DocumentItem> {
  const form = new FormData();
  form.append("file", file);
  return apiFetch("/api/documents/upload", {
    method: "POST",
    body: form,
  });
}

export async function pollIngestionJob(jobId: string): Promise<DocumentItem> {
  return apiFetch(`/api/documents/jobs/${encodeURIComponent(jobId)}`);
}

export async function deleteDocument(docId: string): Promise<void> {
  await apiFetch(`/api/documents/${encodeURIComponent(docId)}`, {
    method: "DELETE",
  });
}

export async function seedSampleDocuments(): Promise<DocumentItem[]> {
  return apiFetch("/api/documents/seed-samples", {
    method: "POST",
  });
}

export async function fetchEvaluationReport(): Promise<EvalReport> {
  return apiFetch("/api/evaluation/report");
}

export async function fetchBenchmark60q(): Promise<Benchmark60qReport> {
  return apiFetch("/api/evaluation/benchmark-60q");
}

export async function runEvaluation(retrievalOnly: boolean): Promise<EvalReport> {
  return apiFetch("/api/evaluation/run", {
    method: "POST",
    body: JSON.stringify({ retrieval_only: retrievalOnly }),
  });
}

export async function fetchTelemetry(): Promise<TelemetryData> {
  return apiFetch("/api/analytics/telemetry");
}

export async function fetchPlans(): Promise<{ plans: BillingPlan[] }> {
  return apiFetch("/api/billing/plans");
}

export async function upgradePlan(
  plan: "free" | "pro" | "enterprise"
): Promise<{
  invoice_id: string;
  plan: string;
  amount_usd: number;
  monthly_query_limit: number;
  monthly_doc_limit: number;
}> {
  return apiFetch("/api/billing/upgrade", {
    method: "POST",
    body: JSON.stringify({ plan }),
  });
}

export type StreamEventPayload =
  | { type: "thread"; thread_id: string }
  | { type: "status"; message: string }
  | { type: "tool_start"; tool: string; args: Record<string, unknown> }
  | { type: "tool_end"; tool: string; output_preview: string }
  | { type: "token"; content: string }
  | { type: "error"; message: string }
  | {
      type: "done";
      answer: string;
      thread_id: string;
      retrieval_mode: string;
      tools_used: string[];
      tool_calls_detail: Array<{
        tool_name: string;
        args: Record<string, unknown>;
        output_preview: string;
      }>;
      retrieved_chunks: Array<{
        chunk_id: string;
        source: string;
        page: number;
        stage: string;
        dense_score: number | null;
        sparse_score: number | null;
        rrf_score: number | null;
        rerank_score: number | null;
        content: string;
      }>;
      latency_seconds: number;
      model_name: string;
    };

export async function streamAgentChat(
  params: {
    query: string;
    thread_id?: string | null;
    retrieval_mode: RetrievalMode;
  },
  onEvent: (event: StreamEventPayload) => void,
  signal?: AbortSignal
): Promise<void> {
  const workspaceId = getOrCreateWorkspaceId();
  const res = await fetch(`${API_BASE}/api/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(workspaceId ? { "X-Workspace-ID": workspaceId } : {}),
    },
    body: JSON.stringify(params),
    signal,
  });

  if (!res.ok) {
    let detail = `Stream request failed (${res.status})`;
    try {
      const errJson = await res.json();
      detail = errJson.detail || detail;
    } catch {
      // ignore
    }
    throw new Error(detail);
  }

  if (!res.body) {
    throw new Error("Streaming response body missing.");
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";

    for (const rawLine of lines) {
      const line = rawLine.trim();
      if (!line.startsWith("data:")) continue;
      const jsonStr = line.slice(5).trim();
      if (!jsonStr) continue;
      try {
        const parsed = JSON.parse(jsonStr) as StreamEventPayload;
        onEvent(parsed);
      } catch {
        // skip malformed chunk
      }
    }
  }
}
