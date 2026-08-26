export type RequirementState = {
  conversation_id: string;
  state_revision: number;
  last_turn_revision: number;
  accepted_turn_ids: string[];
  criteria: Array<{ criterion: string; value: unknown; status: string; kind: string; history: unknown[] }>;
  unsupported_claims: unknown[];
  status: "COLLECTING" | "READY";
  unresolved_fields: string[];
  readiness_explanation: string;
  rule_set_version: string;
};

export type MatchingResponse = {
  action: "FOLLOW_UP" | "MATCHES" | "NO_MATCHES" | "ERROR";
  state: RequirementState;
  intent?: unknown;
  question?: string | null;
  matches: Array<{ rank: number; listing_id: string; title: string | null; monthly_rent_sgd: string | number | null; bedrooms: number | null; bathrooms: string | number | null; furnished_status: string | null; match_score: number; reasons: string[] }>;
  error_code?: string | null;
};

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
const API_TOKEN = process.env.NEXT_PUBLIC_API_TOKEN;

export async function sendMatchingTurn(conversationId: string, turnRevision: number, message: string, state: RequirementState | null): Promise<MatchingResponse> {
  if (!API_TOKEN) throw new Error("API token is not configured. Set NEXT_PUBLIC_API_TOKEN.");
  const response = await fetch(`${API_BASE_URL}/api/v1/rentals/conversation`, { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${API_TOKEN}` }, body: JSON.stringify({ conversation_id: conversationId, turn_revision: turnRevision, message, state }) });
  const body = await response.json().catch(() => null) as { detail?: { code?: string } } | null;
  if (!response.ok) throw new Error(body?.detail?.code ?? `Matching failed (${response.status}).`);
  return body as unknown as MatchingResponse;
}
