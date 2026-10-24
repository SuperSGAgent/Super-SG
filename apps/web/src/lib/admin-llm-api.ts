import { authorizedUserFetch } from "@/lib/auth-client";

export type LLMProviderType = "openai" | "grok" | "openai_compatible" | "local";
export type LLMCapabilities = { structuredOutput: boolean; jsonObject: boolean; jsonSchema: boolean; tools: boolean; stream: boolean; vision: boolean; contextWindow: number | null };
export type LLMPricing = { inputMicrousdPerMillionTokens?: number; outputMicrousdPerMillionTokens?: number };
export interface LLMProfileInput { name: string; providerType: LLMProviderType; baseUrl: string; model: string; apiKeyEnv: string | null; enabled: boolean; capabilities: LLMCapabilities; pricing: LLMPricing; dataEgressPolicy: "configured_endpoint" | "local_only" }
export interface LLMProfile extends LLMProfileInput { id: string; keyConfigured: boolean; isActive: boolean; createdBy: string; updatedBy: string; createdAt: string; updatedAt: string }
export type VersionedProfile = { id: string; name: string; version: number; configuration: Record<string, unknown>; createdBy: string; createdAt: string };
export type AgentReleaseStatus = "draft" | "evaluated" | "staged" | "active" | "retired";
export type AgentRelease = { id: string; name: string; version: number; status: AgentReleaseStatus; isDefault: boolean; model: string; providerType: string; fallbackModel: string | null; behaviorProfile: { name: string; version: number }; policyProfile: { name: string; version: number }; protocolVersion: string; evaluationSummary: Record<string, unknown>; activatedAt: string | null; createdAt: string };
export type AgentReleaseAudit = { id: string; releaseId: string; action: string; actor: string; reason: string; details: Record<string, unknown>; createdAt: string };
export type AgentEvaluation = { id: string; releaseId: string; datasetVersion: string; artifactSha256: string; thresholdVersion: string; status: "passed" | "failed"; metrics: Record<string, number>; failures: string[]; createdBy: string; createdAt: string };
export type EvaluationMetrics = { scenarioCount: number; requirementRetentionRate: number; structuredSuccessRate: number; toolSuccessRate: number; hardViolationRate: number; unsupportedClaimRate: number; p95LatencyMs: number; estimatedCostMicrousd: number; evaluationBudgetMicrousd: number };
export type AgentRollout = { id: string; releaseId: string; baselineReleaseId: string; phase: "shadow" | "canary" | "production" | "completed" | "rolled_back"; status: "running" | "paused" | "completed" | "rolled_back"; authorizedTaskIds: string[]; shadowPercent: number; canaryPercent: number; minimumSamples: number; metrics: Record<string, unknown>; sourceSha: string; databaseRevision: string; provider: string; createdBy: string; reason: string; phaseStartedAt: string; createdAt: string; completedAt: string | null };

function camelize(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(camelize);
  if (value === null || typeof value !== "object") return value;
  return Object.fromEntries(Object.entries(value as Record<string, unknown>).map(([key, item]) => [key.replace(/_([a-z])/g, (_, letter: string) => letter.toUpperCase()), camelize(item)]));
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await authorizedUserFetch(`/api/v1/admin/llm-profiles${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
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
  return JSON.stringify({ name: input.name, provider_type: input.providerType, base_url: input.baseUrl, model: input.model, api_key_env: input.apiKeyEnv || null, enabled: input.enabled, capabilities: { structured_output: input.capabilities.structuredOutput, json_object: input.capabilities.jsonObject, json_schema: input.capabilities.jsonSchema, tools: input.capabilities.tools, stream: input.capabilities.stream, vision: input.capabilities.vision, context_window: input.capabilities.contextWindow }, pricing: { input_microusd_per_million_tokens: input.pricing.inputMicrousdPerMillionTokens, output_microusd_per_million_tokens: input.pricing.outputMicrousdPerMillionTokens }, data_egress_policy: input.dataEgressPolicy });
}

export function listLLMProfiles(): Promise<LLMProfile[]> { return request(""); }
export function createLLMProfile(input: LLMProfileInput): Promise<LLMProfile> { return request("", { method: "POST", body: body(input) }); }
export function updateLLMProfile(id: string, input: LLMProfileInput): Promise<LLMProfile> { return request(`/${encodeURIComponent(id)}`, { method: "PUT", body: body(input) }); }
export function activateLLMProfile(id: string): Promise<LLMProfile> { return request(`/${encodeURIComponent(id)}/activate`, { method: "POST" }); }
export function listBehaviorProfiles(): Promise<VersionedProfile[]> { return request("/behaviors"); }
export function createBehaviorProfile(name: string, additionalInstructions = ""): Promise<VersionedProfile> { return request("/behaviors", { method: "POST", body: JSON.stringify({ name, prompts: {}, language: "user_language", tone: "professional_concise", knowledge_version: "rental-domain-v1", additional_instructions: additionalInstructions }) }); }
export function listPolicyProfiles(): Promise<VersionedProfile[]> { return request("/policies"); }
export function createPolicyProfile(name: string, options: { maxOutputTokens?: number; dataEgressPolicy?: "configured_endpoint" | "local_only"; capabilities?: Array<"journey" | "secondhand">; structuredOutput?: "json_object" | "json_schema_v1" } = {}): Promise<VersionedProfile> {
  const capabilities = options.capabilities ?? [];
  return request("/policies", { method: "POST", body: JSON.stringify({ name,
    allowed_roles: ["intent", "rental_intake", "owner_intake", ...(capabilities.length ? ["conversation"] : [])],
    enabled_capabilities: capabilities, capability_structured_output: options.structuredOutput ?? "json_object", max_calls_per_turn: 1,
    max_output_tokens: options.maxOutputTokens ?? 800,
    fallback_on: ["LLM.TIMEOUT", "LLM.RATE_LIMITED", "LLM.UPSTREAM_FAILED"],
    data_egress_policy: options.dataEgressPolicy ?? "configured_endpoint" }) });
}
export function listAgentReleases(): Promise<AgentRelease[]> { return request("/releases"); }
export function createAgentRelease(input: { name: string; modelProfileId: string; fallbackModelProfileId: string | null; behaviorProfileId: string; policyProfileId: string }): Promise<AgentRelease> { return request("/releases", { method: "POST", body: JSON.stringify({ name: input.name, model_profile_id: input.modelProfileId, fallback_model_profile_id: input.fallbackModelProfileId, behavior_profile_id: input.behaviorProfileId, policy_profile_id: input.policyProfileId }) }); }
export function evaluateAgentRelease(id: string, input: { datasetVersion: string; artifactSha256: string; metrics: EvaluationMetrics }): Promise<AgentEvaluation> { return request(`/releases/${encodeURIComponent(id)}/evaluations`, { method: "POST", body: JSON.stringify({ dataset_version: input.datasetVersion, artifact_sha256: input.artifactSha256, metrics: { scenario_count: input.metrics.scenarioCount, requirement_retention_rate: input.metrics.requirementRetentionRate, structured_success_rate: input.metrics.structuredSuccessRate, tool_success_rate: input.metrics.toolSuccessRate, hard_violation_rate: input.metrics.hardViolationRate, unsupported_claim_rate: input.metrics.unsupportedClaimRate, p95_latency_ms: input.metrics.p95LatencyMs, estimated_cost_microusd: input.metrics.estimatedCostMicrousd, evaluation_budget_microusd: input.metrics.evaluationBudgetMicrousd } }) }); }
export function stageAgentRelease(id: string, reason: string): Promise<AgentRelease> { return request(`/releases/${encodeURIComponent(id)}/stage`, { method: "POST", body: JSON.stringify({ reason }) }); }
export function activateAgentRelease(id: string, reason: string): Promise<AgentRelease> { return request(`/releases/${encodeURIComponent(id)}/activate`, { method: "POST", body: JSON.stringify({ reason }) }); }
export function retireAgentRelease(id: string, reason: string): Promise<AgentRelease> { return request(`/releases/${encodeURIComponent(id)}/retire`, { method: "POST", body: JSON.stringify({ reason }) }); }
export function listAgentEvaluations(): Promise<AgentEvaluation[]> { return request("/evaluations"); }
export function assignTaskAgentRelease(releaseId: string, taskId: string, reason: string): Promise<{ taskId: string; releaseId: string; effectiveNextTurn: boolean }> { return request(`/releases/${encodeURIComponent(releaseId)}/assign-task`, { method: "POST", body: JSON.stringify({ task_id: taskId, reason }) }); }
export function listAgentReleaseAudit(): Promise<AgentReleaseAudit[]> { return request("/release-audit"); }

async function rolloutRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await authorizedUserFetch(`/api/v1/admin/rollouts${path}`, { ...init, headers: { "Content-Type": "application/json", ...init?.headers }, cache: "no-store" });
  if (response.status === 401 || response.status === 403) throw new Error("You are not authorized to manage releases.");
  if (!response.ok) { const payload = await response.json().catch(() => null) as { detail?: { code?: string; failures?: string[] } } | null; throw new Error([payload?.detail?.code ?? `Rollout API failed (${response.status}).`, ...(payload?.detail?.failures ?? [])].join(" ")); }
  return camelize(await response.json()) as T;
}

export function listAgentRollouts(): Promise<AgentRollout[]> { return rolloutRequest(""); }
export function createAgentRollout(input: { releaseId: string; authorizedTaskIds: string[]; shadowPercent: number; canaryPercent: number; minimumSamples: number; reason: string }): Promise<AgentRollout> { return rolloutRequest("", { method: "POST", body: JSON.stringify({ release_id: input.releaseId, authorized_task_ids: input.authorizedTaskIds, shadow_percent: input.shadowPercent, canary_percent: input.canaryPercent, minimum_samples: input.minimumSamples, reason: input.reason }) }); }
export function advanceAgentRollout(id: string, reason: string): Promise<AgentRollout> { return rolloutRequest(`/${encodeURIComponent(id)}/advance`, { method: "POST", body: JSON.stringify({ reason }) }); }
export function rollbackAgentRollout(id: string, reason: string): Promise<AgentRollout> { return rolloutRequest(`/${encodeURIComponent(id)}/rollback`, { method: "POST", body: JSON.stringify({ reason }) }); }
