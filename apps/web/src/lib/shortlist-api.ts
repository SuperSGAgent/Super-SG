import { authorizedUserFetch } from "@/lib/auth-client";

export type SavedListingStatus = "active" | "inactive" | "missing";

export type SavedListing = {
  listingId: string;
  savedAt: string;
  savedStatus: "saved";
  listingStatus: SavedListingStatus;
  title: string | null;
  monthlyRentSgd: number | null;
  bedrooms: number | null;
  sourceName: string | null;
  sourceUrl: string | null;
};

export class ShortlistApiError extends Error {
  constructor(public readonly status: number, message: string) {
    super(message);
    this.name = "ShortlistApiError";
  }

  get isUnauthorized() { return this.status === 401 || this.status === 403; }
}

type ApiListing = {
  title?: string | null;
  monthly_rent_sgd?: number | null;
  bedrooms?: number | null;
  source_name?: string | null;
  source_url?: string | null;
};

type ApiSavedListing = {
  listing_id: string;
  saved_at?: string;
  saved_status?: string;
  listing_status: string;
  listing?: ApiListing | null;
  title?: string | null;
  monthly_rent_sgd?: number | null;
  bedrooms?: number | null;
  source_name?: string | null;
  source_url?: string | null;
};

async function apiRequest(path: string, init: RequestInit = {}) {
  const response = await authorizedUserFetch(path, init);
  if (!response.ok) {
    let message = response.status === 401 || response.status === 403
      ? "Sign in to manage saved listings."
      : "Saved listings could not be updated. Try again.";
    try {
      const body = await response.json() as { detail?: string };
      if (typeof body.detail === "string" && body.detail) message = body.detail;
    } catch { /* The bounded status is enough when the response has no JSON body. */ }
    throw new ShortlistApiError(response.status, message);
  }
  if (response.status === 204) return null;
  return response.json() as Promise<unknown>;
}

function normalize(item: ApiSavedListing): SavedListing {
  const listing = item.listing ?? item;
  const rawStatus = item.listing_status.toLowerCase();
  const listingStatus: SavedListingStatus = rawStatus === "active" ? "active" : rawStatus === "inactive" ? "inactive" : "missing";
  return {
    listingId: item.listing_id,
    savedAt: item.saved_at ?? "",
    savedStatus: "saved",
    listingStatus,
    title: listing.title ?? null,
    monthlyRentSgd: listing.monthly_rent_sgd ?? null,
    bedrooms: listing.bedrooms ?? null,
    sourceName: listing.source_name ?? null,
    sourceUrl: listing.source_url ?? null,
  };
}

export async function listShortlist(): Promise<SavedListing[]> {
  const payload = await apiRequest("/api/v1/shortlist");
  const items = Array.isArray(payload) ? payload : (payload as { items?: unknown[] } | null)?.items;
  if (!Array.isArray(items)) throw new ShortlistApiError(502, "Saved listings returned an invalid response.");
  return items.map((item) => normalize(item as ApiSavedListing));
}

export async function addToShortlist(listingId: string): Promise<SavedListing> {
  const payload = await apiRequest("/api/v1/shortlist", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ listing_id: listingId }),
  });
  return normalize(payload as ApiSavedListing);
}

export async function removeFromShortlist(listingId: string): Promise<void> {
  await apiRequest(`/api/v1/shortlist/${encodeURIComponent(listingId)}`, { method: "DELETE" });
}
