"use client";

import { createClient, type Session } from "@supabase/supabase-js";

const SUPABASE_URL = process.env.NEXT_PUBLIC_SUPABASE_URL;
const SUPABASE_ANON_KEY = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";

let client: ReturnType<typeof createClient> | null = null;

export function getSupabaseClient() {
  if (!SUPABASE_URL || !SUPABASE_ANON_KEY) {
    throw new Error("Authentication is not configured.");
  }
  client ??= createClient(SUPABASE_URL, SUPABASE_ANON_KEY, {
    auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: true },
  });
  return client;
}

export function sessionIsGuest(session: Session | null): boolean {
  return session?.user?.is_anonymous === true;
}

export async function ensureSession(): Promise<Session> {
  const auth = getSupabaseClient().auth;
  const { data, error } = await auth.getSession();
  if (error) throw error;
  if (data.session) return data.session;
  const created = await auth.signInAnonymously();
  if (created.error || !created.data.session) {
    throw created.error ?? new Error("Guest session could not be created.");
  }
  return created.data.session;
}

export async function getUserAccessToken(): Promise<string> {
  return (await ensureSession()).access_token;
}

export async function authorizedUserFetch(path: string, init: RequestInit = {}) {
  const token = await getUserAccessToken();
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${token}`);
  return fetch(`${API_BASE_URL}${path}`, { ...init, headers });
}

export async function claimGuestHistory(
  guestToken: string,
  accountToken: string,
): Promise<void> {
  const response = await fetch(`${API_BASE_URL}/api/v1/auth/claim-guest`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${accountToken}`,
      "X-Guest-Token": guestToken,
    },
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null) as { detail?: { code?: string } } | null;
    if (payload?.detail?.code !== "AUTH.GUEST_ALREADY_CLAIMED") {
      throw new Error("Your Guest history could not be attached to this account.");
    }
  }
}
