const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
const API_TOKEN = process.env.NEXT_PUBLIC_API_TOKEN;

export type RuntimeControl = { controlKey: string; enabled: boolean; monthlyTokenBudget: number | null; monthlyCostMicrousdBudget: number | null; updatedBy: string; reason: string; updatedAt: string };
export type UsageSummary = { month: string; inputTokens: number; outputTokens: number; totalTokens: number; estimatedCostMicrousd: number | null; unpricedEvents: number; eventCount: number; monthlyTokenBudget: number | null; monthlyCostMicrousdBudget: number | null };
export type DataQuality = { total: number; missingRent: number; missingDescription: number; missingGeo: number; missingPostal: number; missingMedia: number; lastProjectedAt: string | null };
export type AuditedTurn = { turnId: string; taskId: string; workflowRunId: string | null; sequence: number; basePreferenceRevision: number; resultingPreferenceRevision: number; changedFields: string[]; model: string; releaseId: string | null; fallbackUsed: boolean; usage: Record<string, number | null>; latencyMs: number | null; runStatus: string | null; phase: string | null; tools: Array<{ name: string; version: string; status: string; errorCode: string | null; resultKeys: string[] }>; createdAt: string };
export type GovernanceAudit = { id: string; action: string; actor: string; reason: string; targetType: string; targetId: string; details: Record<string, unknown>; createdAt: string };
export type OperationsStatus = { status: "ready" | "attention_required"; launchStatus: "ready" | "blocked"; launchBlockers: string[]; sourceSha: string; databaseRevisions: string[]; expectedDatabaseRevision: string; queues: { acquisitionActive: number; acquisitionStale: number; workflowActive: number; workflowStale: number; rolloutActive: number }; workers: Array<{ serviceName: string; instanceId: string; sourceSha: string; status: string; lastSeenAt: string; fresh: boolean; details: Record<string, unknown> }>; capabilities: { acquisitionStorageConfigured: boolean; llmProviderConfigured: boolean; routeProviderConfigured: boolean; authCaptchaConfigured: boolean; authEmailDeliveryConfigured: boolean }; backup: { status: string; detail: string } };

function camelize(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(camelize);
  if (value === null || typeof value !== "object") return value;
  return Object.fromEntries(Object.entries(value as Record<string, unknown>).map(([key, item]) => [key.replace(/_([a-z])/g, (_, letter: string) => letter.toUpperCase()), camelize(item)]));
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  if (!API_TOKEN) throw new Error("Administrator API token is not configured.");
  const response = await fetch(`${API_BASE_URL}/api/v1/admin/governance${path}`, { ...init, headers: { "Content-Type": "application/json", Authorization: `Bearer ${API_TOKEN}`, ...init?.headers }, cache: "no-store" });
  if (response.status === 401 || response.status === 403) throw new Error("You are not authorized to access governance controls.");
  if (!response.ok) { const payload = await response.json().catch(() => null) as { detail?: { code?: string } } | null; throw new Error(payload?.detail?.code ?? `Governance API failed (${response.status}).`); }
  return camelize(await response.json()) as T;
}

export function listRuntimeControls(): Promise<RuntimeControl[]> { return request("/controls"); }
export function updateRuntimeControl(controlKey: string, input: { enabled: boolean; monthlyTokenBudget: number | null; monthlyCostMicrousdBudget: number | null; reason: string }): Promise<RuntimeControl> { return request(`/controls/${encodeURIComponent(controlKey)}`, { method: "PUT", body: JSON.stringify({ enabled: input.enabled, monthly_token_budget: input.monthlyTokenBudget, monthly_cost_microusd_budget: input.monthlyCostMicrousdBudget, reason: input.reason }) }); }
export function getGovernanceUsage(): Promise<UsageSummary> { return request("/usage"); }
export function getDataQuality(): Promise<DataQuality> { return request("/data-quality"); }
export function listAuditedTurns(): Promise<AuditedTurn[]> { return request("/turns"); }
export function listGovernanceAudit(): Promise<GovernanceAudit[]> { return request("/audit"); }
export async function getOperationsStatus(): Promise<OperationsStatus> {
  if (!API_TOKEN) throw new Error("Administrator API token is not configured.");
  const response = await fetch(`${API_BASE_URL}/api/v1/admin/operations/status`, { headers: { Authorization: `Bearer ${API_TOKEN}` }, cache: "no-store" });
  if (response.status === 401 || response.status === 403) throw new Error("You are not authorized to access operational status.");
  if (!response.ok) throw new Error(`Operations API failed (${response.status}).`);
  return camelize(await response.json()) as OperationsStatus;
}
export function replayRun(runId: string): Promise<{ runId: string; mode: "read_only"; events: unknown[] }> { return request(`/runs/${encodeURIComponent(runId)}/replay`); }
export function rerunReadOnly(runId: string, reason: string): Promise<{ runId: string; sourceRunId: string; mode: "read_only" }> { return request(`/runs/${encodeURIComponent(runId)}/rerun`, { method: "POST", body: JSON.stringify({ reason }) }); }
