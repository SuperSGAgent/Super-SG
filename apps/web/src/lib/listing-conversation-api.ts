export type FieldStatus = "PRESENT" | "MISSING" | "AMBIGUOUS" | "INVALID";
export type DraftListing = {
  conversation_id: string;
  revision: number;
  values: Record<string, unknown>;
  statuses: Record<string, FieldStatus>;
  field_sources: Record<string, number>;
};
export type ConversationResponse = {
  action: "FOLLOW_UP" | "CONFIRMATION" | "SAVED" | "VALIDATION_ERROR";
  draft: DraftListing;
  question: string | null;
  summary: Record<string, unknown>;
  result: { identity: { listing_id: string | null } } | null;
  error_code: string | null;
};
import { authorizedUserFetch } from "@/lib/auth-client";

export async function sendListingConversationTurn(
  conversationId: string,
  turnRevision: number,
  message: string,
  draft: DraftListing | null,
): Promise<ConversationResponse> {
  const response = await authorizedUserFetch("/api/v1/listings/conversation", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ conversation_id: conversationId, turn_revision: turnRevision, message, draft }),
  });
  const body = await response.json().catch(() => null) as { detail?: { code?: string } } | null;
  if (!response.ok) throw new Error(body?.detail?.code ?? `Listing intake failed (${response.status}).`);
  return body as unknown as ConversationResponse;
}
