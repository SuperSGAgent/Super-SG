const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
const API_TOKEN = process.env.NEXT_PUBLIC_API_TOKEN;

export type LLMProviderType = "openai" | "grok" | "openai_compatible" | "local";
export type LLMCapabilities = { structuredOutput: boolean; jsonObject: boolean; jsonSchema: boolean; tools: boolean; stream: boolean; vision: boolean; contextWindow: number | null };
export interface LLMProfileInput { name: string; providerType: LLMProviderType; baseUrl: string; model: string; apiKeyEnv: string | null; enabled: boolean; capabilities: LLMCapabilities; dataEgressPolicy: "configured_endpoint" | "local_only" }
export interface LLMProfile extends LLMProfileInput { id: string; keyConfigured: boolean; isActive: boolean; createdBy: string; updatedBy: string; createdAt: string; updatedAt: string }
export type VersionedProfile = { id: string; name: string; version: number; configuration: Record<string, unknown>; createdBy: string; createdAt: string };
export type AgentRelease = { id: string; name: string; version: number; status: "published" | "retired"; isDefault: boolean; model: string; providerType: string; fallbackModel: string | null; behaviorProfile: { name: string; version: number }; policyProfile: { name: string; version: number }; protocolVersion: string; evaluationSummary: Record<string, unknown>; createdAt: string };
export type AgentReleaseAudit = { id: string; releaseId: string; action: string; actor: string; reason: string; details: Record<string, unknown>; createdAt: string };

function camelize(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(camelize);
  if (value === null || typeof value !== "object") return value;
  return Object.fromEntries(Object.entries(value as Record<string, unknown>).map(([key, item]) => [key.replace(/_([a-z])/g, (_, letter: string) => letter.toUpperCase()), camelize(item)]));
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  if (!API_TOKEN) throw new Error("Administrator API token is not configured.");
  const response = await fetch(`${API_BASE_URL}/api/v1/admin/llm-profiles${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${API_TOKEN}`, ...init?.headers },
    cache: "no-store",
  });
  if (response.status === 401 || response.status === 403) throw new Error("You are not authorized to manage AI models.");
  if (!response.ok) {
    const payload = await response.json().catch(() => null) as { detail?: { code?: string } } | null;
    throw new Error(payload?.detail?.code ?? `AI model API failed (${response.status}).`);
  }
  return camelize(await response.json()) as T;
}

function body(input: LLMProfileInput) {
  return JSON.stringify({ name: input.name, provider_type: input.providerType, base_url: input.baseUrl, model: input.model, api_key_env: input.apiKeyEnv || null, enabled: input.enabled, capabilities: { structured_output: input.capabilities.structuredOutput, json_object: input.capabilities.jsonObject, json_schema: input.capabilities.jsonSchema, tools: input.capabilities.tools, stream: input.capabilities.stream, vision: input.capabilities.vision, context_window: input.capabilities.contextWindow }, data_egress_policy: input.dataEgressPolicy });
}

export function listLLMProfiles(): Promise<LLMProfile[]> { return request(""); }
export function createLLMProfile(input: LLMProfileInput): Promise<LLMProfile> { return request("", { method: "POST", body: body(input) }); }
export function updateLLMProfile(id: string, input: LLMProfileInput): Promise<LLMProfile> { return request(`/${encodeURIComponent(id)}`, { method: "PUT", body: body(input) }); }
export function activateLLMProfile(id: string): Promise<LLMProfile> { return request(`/${encodeURIComponent(id)}/activate`, { method: "POST" }); }
export function listBehaviorProfiles(): Promise<VersionedProfile[]> { return request("/behaviors"); }
export function createBehaviorProfile(name: string, additionalInstructions = ""): Promise<VersionedProfile> { return request("/behaviors", { method: "POST", body: JSON.stringify({ name, prompts: {}, language: "user_language", tone: "professional_concise", knowledge_version: "rental-domain-v1", additional_instructions: additionalInstructions }) }); }
export function listPolicyProfiles(): Promise<VersionedProfile[]> { return request("/policies"); }
export function createPolicyProfile(name: string, options: { maxOutputTokens?: number; dataEgressPolicy?: "configured_endpoint" | "local_only" } = {}): Promise<VersionedProfile> { return request("/policies", { method: "POST", body: JSON.stringify({ name, allowed_roles: ["intent", "rental_intake", "owner_intake"], max_calls_per_turn: 1, max_output_tokens: options.maxOutputTokens ?? 800, fallback_on: ["LLM.TIMEOUT", "LLM.RATE_LIMITED", "LLM.UPSTREAM_FAILED"], data_egress_policy: options.dataEgressPolicy ?? "configured_endpoint" }) }); }
export function listAgentReleases(): Promise<AgentRelease[]> { return request("/releases"); }
export function createAgentRelease(input: { name: string; modelProfileId: string; fallbackModelProfileId: string | null; behaviorProfileId: string; policyProfileId: string; evidence: string }): Promise<AgentRelease> { return request("/releases", { method: "POST", body: JSON.stringify({ name: input.name, model_profile_id: input.modelProfileId, fallback_model_profile_id: input.fallbackModelProfileId, behavior_profile_id: input.behaviorProfileId, policy_profile_id: input.policyProfileId, evaluation_summary: { qualified: true, evidence: input.evidence } }) }); }
export function activateAgentRelease(id: string): Promise<AgentRelease> { return request(`/releases/${encodeURIComponent(id)}/activate`, { method: "POST" }); }
export function assignTaskAgentRelease(releaseId: string, taskId: string, reason: string): Promise<{ taskId: string; releaseId: string; effectiveNextTurn: boolean }> { return request(`/releases/${encodeURIComponent(releaseId)}/assign-task`, { method: "POST", body: JSON.stringify({ task_id: taskId, reason }) }); }
export function listAgentReleaseAudit(): Promise<AgentReleaseAudit[]> { return request("/release-audit"); }
