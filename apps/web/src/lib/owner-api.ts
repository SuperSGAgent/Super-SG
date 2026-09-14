const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
const API_TOKEN = process.env.NEXT_PUBLIC_API_TOKEN;

export type OwnerListingDraft = {
  title: string; address: string; rental_mode: "whole_unit" | "shared";
  property_type: "condominium" | "apartment" | "hdb_block" | "landed" | "other";
  monthly_rent_sgd: number; bedrooms: number; bathrooms: number | null;
  area_sqft: number | null; available_from: string | null;
  furnishing: "furnished" | "partially_furnished" | "unfurnished" | null;
  lease_term: string; description: string;
};

function auth() { if (!API_TOKEN) throw new Error("API token is not configured."); return `Bearer ${API_TOKEN}`; }

export async function routeSuperIntent(message: string, taskId?: string | null) {
  const response = await fetch(`${API_BASE_URL}/api/v1/super-intent`, { method: "POST", headers: { Authorization: auth(), "Content-Type": "application/json" }, body: JSON.stringify({ message, task_id: taskId ?? null }) });
  if (!response.ok) throw new Error(`Super unavailable (${response.status}).`);
  return response.json() as Promise<{ intent: "find_home" | "list_property" | "unclear"; reply: string; model: string }>;
}

export async function transcribeSpeech(audio: Blob) {
  const response = await fetch(`${API_BASE_URL}/api/v1/speech/transcriptions`, {
    method: "POST",
    headers: { Authorization: auth(), "Content-Type": audio.type || "audio/webm" },
    body: audio,
  });
  if (!response.ok) throw new Error(`语音识别失败 (${response.status})。`);
  return response.json() as Promise<{ text: string; model: string }>;
}

export async function ownerChat(messages: Array<{ role: "user" | "assistant"; content: string }>, taskId?: string | null) {
  const response = await fetch(`${API_BASE_URL}/api/v1/owner-chat`, { method: "POST", headers: { Authorization: auth(), "Content-Type": "application/json" }, body: JSON.stringify({ messages, task_id: taskId ?? null }) });
  if (!response.ok) throw new Error(`Owner assistant unavailable (${response.status}).`);
  return response.json() as Promise<{ reply: string; model: string; ready: boolean; listing: OwnerListingDraft | null }>;
}

export async function uploadListingMedia(file: File, uploadSessionId: string) {
  const response = await fetch(`${API_BASE_URL}/api/v1/listing-media`, { method: "POST", headers: { Authorization: auth(), "Content-Type": file.type, "X-Upload-Session-Id": uploadSessionId, "X-Filename": encodeURIComponent(file.name) }, body: file });
  if (!response.ok) throw new Error(`Media upload failed (${response.status}).`);
  return response.json() as Promise<{ id: string; media_type: "image" | "video"; url: string; analysis: string | null; analysis_status: "completed" | "skipped_too_large" | "unavailable" | "failed" }>;
}

export async function publishOwnerListing(uploadSessionId: string, mediaIds: string[], listing: OwnerListingDraft) {
  const response = await fetch(`${API_BASE_URL}/api/v1/owner-listings`, { method: "POST", headers: { Authorization: auth(), "Content-Type": "application/json" }, body: JSON.stringify({ upload_session_id: uploadSessionId, media_ids: mediaIds, listing }) });
  if (!response.ok) throw new Error(`Listing publish failed (${response.status}).`);
  return response.json() as Promise<{ listing_id: string; media_count: number; status: string }>;
}
