const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
const API_TOKEN = process.env.NEXT_PUBLIC_API_TOKEN;

export type WorkflowToolStatus = "queued" | "running" | "retryable" | "succeeded" | "failed" | "cancelled" | "stale";

export interface WorkflowToolRun {
  id: string;
  runId: string;
  taskId: string;
  toolName: string;
  toolVersion: string;
  status: WorkflowToolStatus;
  phase: string;
  attemptCount: number;
  maxAttempts: number;
  expectedPreferenceRevision: number;
  resultPreferenceRevision: number | null;
  errorCode: string | null;
  createdAt: string;
  updatedAt: string;
}

function camelize(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(camelize);
  if (value === null || typeof value !== "object") return value;
  return Object.fromEntries(Object.entries(value as Record<string, unknown>).map(([key, item]) => [key.replace(/_([a-z])/g, (_, letter: string) => letter.toUpperCase()), camelize(item)]));
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  if (!API_TOKEN) throw new Error("Administrator API token is not configured.");
  const response = await fetch(`${API_BASE_URL}/api/v1/admin/rental-workflows${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${API_TOKEN}`, ...init?.headers },
    cache: "no-store",
  });
  if (response.status === 401 || response.status === 403) throw new Error("You are not authorized to manage workflow runs.");
  if (!response.ok) {
    const payload = await response.json().catch(() => null) as { detail?: { code?: string } } | null;
    throw new Error(payload?.detail?.code ?? `Workflow API failed (${response.status}).`);
  }
  return camelize(await response.json()) as T;
}

export async function listWorkflowToolRuns(status?: WorkflowToolStatus): Promise<WorkflowToolRun[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  const payload = await request<{ items: WorkflowToolRun[] }>(`/tool-runs${query}`);
  return payload.items;
}

export function cancelWorkflowToolRun(id: string): Promise<{ id: string; status: WorkflowToolStatus }> {
  return request(`/tool-runs/${encodeURIComponent(id)}/cancel`, { method: "POST" });
}
