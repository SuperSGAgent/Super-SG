const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
const API_TOKEN = process.env.NEXT_PUBLIC_API_TOKEN;

export type LLMProviderType = "openai" | "grok" | "openai_compatible" | "local";
export interface LLMProfileInput { name: string; providerType: LLMProviderType; baseUrl: string; model: string; apiKeyEnv: string | null; enabled: boolean }
export interface LLMProfile extends LLMProfileInput { id: string; keyConfigured: boolean; isActive: boolean; createdBy: string; updatedBy: string; createdAt: string; updatedAt: string }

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
  return JSON.stringify({ name: input.name, provider_type: input.providerType, base_url: input.baseUrl, model: input.model, api_key_env: input.apiKeyEnv || null, enabled: input.enabled });
}

export function listLLMProfiles(): Promise<LLMProfile[]> { return request(""); }
export function createLLMProfile(input: LLMProfileInput): Promise<LLMProfile> { return request("", { method: "POST", body: body(input) }); }
export function updateLLMProfile(id: string, input: LLMProfileInput): Promise<LLMProfile> { return request(`/${encodeURIComponent(id)}`, { method: "PUT", body: body(input) }); }
export function activateLLMProfile(id: string): Promise<LLMProfile> { return request(`/${encodeURIComponent(id)}/activate`, { method: "POST" }); }
