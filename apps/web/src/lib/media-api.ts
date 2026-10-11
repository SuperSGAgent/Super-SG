import { authorizedUserFetch } from "@/lib/auth-client";

export type MediaReference = { id: string; kind: "core" | "staged" };
export type MediaGrant = MediaReference & { url: string | null; expires_at: string | null; availability: "available" | "unavailable" };
type Pending = { ref: MediaReference; resolve: (value: MediaGrant | null) => void };
const baseUrl = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
let subject: string | null = null;
let generation = 0;
const grants = new Map<string, MediaGrant>();
const pending = new Map<string, Pending[]>();
let scheduled = false;

export function resetMediaSession(nextSubject: string | null) {
  if (subject === nextSubject) return;
  subject = nextSubject; generation += 1; grants.clear();
  for (const items of pending.values()) for (const item of items) item.resolve(null);
  pending.clear();
}

const keyFor = (ref: MediaReference, admin: boolean) => `${admin ? "review" : "user"}:${ref.kind}:${ref.id}`;

export function requestMediaGrant(ref: MediaReference, forSubject: string, admin = false, refresh = false): Promise<MediaGrant | null> {
  if (subject !== forSubject) return Promise.resolve(null);
  const key = keyFor(ref, admin);
  const cached = grants.get(key);
  if (!refresh && cached?.url && Date.parse(cached.expires_at ?? "") > Date.now() + 5000) return Promise.resolve(cached);
  grants.delete(key);
  return new Promise((resolve) => {
    const items = pending.get(key) ?? [];
    items.push({ ref, resolve }); pending.set(key, items);
    if (!scheduled) { scheduled = true; setTimeout(() => { void flush(); }, 0); }
  });
}

async function flush() {
  scheduled = false;
  const queued = new Map(pending); pending.clear();
  const started = generation;
  for (const admin of [false, true]) {
    const entries = [...queued].filter(([key]) => key.startsWith(admin ? "review:" : "user:"));
    for (let offset = 0; offset < entries.length; offset += 100) {
      const batch = entries.slice(offset, offset + 100);
      let values: MediaGrant[] = [];
      try {
        if (started !== generation) throw new Error("session changed");
        const init = { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ references: batch.map(([, items]) => items[0].ref) }), signal: AbortSignal.timeout(15000) };
        const response = admin
          ? await fetch(`${baseUrl}/api/v1/media/read-urls`, { ...init, headers: { ...init.headers, Authorization: `Bearer ${process.env.NEXT_PUBLIC_API_TOKEN ?? ""}` } })
          : await authorizedUserFetch("/api/v1/media/read-urls", init);
        if (response.ok) values = (await response.json()).items;
      } catch { /* A bounded unavailable state; never fall back to stored URLs. */ }
      for (const [key, items] of batch) {
        const candidate = started === generation && Array.isArray(values) ? values.find((item) => item.id === items[0].ref.id && item.kind === items[0].ref.kind) : undefined;
        const value = candidate?.availability === "available" && candidate.url && Date.parse(candidate.expires_at ?? "") > Date.now() ? candidate : null;
        if (value) grants.set(key, value);
        for (const item of items) item.resolve(value);
      }
    }
  }
}

// Only stable references cross task/cache boundaries, including pre-SPEC-035 snapshots.
export function withoutMediaUrls<T>(value: T): T {
  if (Array.isArray(value)) return value.map(withoutMediaUrls) as T;
  if (!value || typeof value !== "object") return value;
  const record = value as Record<string, unknown>;
  const result: Record<string, unknown> = {};
  for (const [key, item] of Object.entries(record)) {
    if (key === "media" && Array.isArray(item)) {
      result[key] = item.map((asset) => {
        if (!asset || typeof asset !== "object") return asset;
        return Object.fromEntries(Object.entries(asset).filter(([field]) => !["url", "preview", "previewUrl", "preview_url", "expires_at"].includes(field)));
      });
    } else result[key] = withoutMediaUrls(item);
  }
  return result as T;
}
