"use client";

import type { Session } from "@supabase/supabase-js";
import { Fragment, createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { claimGuestHistory, ensureSession, getSupabaseClient, sessionIsGuest } from "@/lib/auth-client";
import { clearUserWorkspaceCaches, synchronizeWorkspaceOwner } from "@/lib/task-cache";
import { currentSessionPermissions, type VerifiedPermissions } from "@/lib/admin-auth";

type AuthContextValue = {
  session: Session | null;
  loading: boolean;
  error: string | null;
  isGuest: boolean;
  email: string | null;
  permissions: string[];
  signIn(email: string, password: string): Promise<void>;
  signUp(email: string, password: string): Promise<void>;
  signOut(): Promise<void>;
  clearError(): void;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const preserveTransition = useRef(false);
  const [verifiedPermissions, setVerifiedPermissions] = useState<VerifiedPermissions | null>(null);

  useEffect(() => {
    if (!session || session.user.is_anonymous === true) return;
    const controller = new AbortController();
    const token = session.access_token;
    void fetch(`${process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000"}/api/v1/auth/session`, {
      headers: { Authorization: `Bearer ${token}` }, cache: "no-store", signal: controller.signal,
    }).then(async (response) => {
      if (!response.ok) throw new Error("Session permissions unavailable");
      const profile = await response.json() as { user_id: string; is_guest: boolean; permissions?: unknown };
      if (controller.signal.aborted) return;
      if (profile.user_id !== session.user.id || profile.is_guest || !Array.isArray(profile.permissions) || !profile.permissions.every((v) => typeof v === "string")) throw new Error("Invalid session permissions");
      setVerifiedPermissions({ token, userId: profile.user_id, permissions: profile.permissions });
    }).catch(() => { if (!controller.signal.aborted) setVerifiedPermissions(null); });
    return () => controller.abort();
  }, [session]);

  useEffect(() => {
    let active = true;
    ensureSession()
      .then((value) => { if (active) { synchronizeWorkspaceOwner(value.user.id); setSession(value); } })
      .catch(() => { if (active) setError("Guest access is temporarily unavailable."); })
      .finally(() => { if (active) setLoading(false); });
    const { data } = getSupabaseClient().auth.onAuthStateChange((_event, value) => {
      // Explicit login settles history ownership before mounting the new workspace.
      if (preserveTransition.current) return;
      if (active && value) {
        synchronizeWorkspaceOwner(value.user.id, preserveTransition.current);
        preserveTransition.current = false;
      }
      if (active) setSession(value);
    });
    return () => { active = false; data.subscription.unsubscribe(); };
  }, []);

  const authenticate = useCallback(async (mode: "signIn" | "signUp", email: string, password: string) => {
    setLoading(true);
    setError(null);
    try {
      const guest = await ensureSession();
      const auth = getSupabaseClient().auth;
      preserveTransition.current = true;
      const result = mode === "signIn"
        ? await auth.signInWithPassword({ email, password })
        : await auth.signUp({ email, password });
      if (result.error || !result.data.session) {
        throw result.error ?? new Error("Email confirmation is required before sign in.");
      }
      if (sessionIsGuest(guest) && !sessionIsGuest(result.data.session)) {
        await claimGuestHistory(guest.access_token, result.data.session.access_token);
      }
      synchronizeWorkspaceOwner(result.data.session.user.id,
        sessionIsGuest(guest) || guest.user.id === result.data.session.user.id);
      preserveTransition.current = false;
      setSession(result.data.session);
    } catch (cause) {
      preserveTransition.current = false;
      // Authentication can succeed while history transfer fails. Reconcile the
      // actual token owner without leaving the old guest workspace mounted.
      const actual = await getSupabaseClient().auth.getSession();
      if (actual.data.session) synchronizeWorkspaceOwner(actual.data.session.user.id);
      else clearUserWorkspaceCaches();
      setSession(actual.data.session);
      const message = cause instanceof Error ? cause.message : "Authentication failed.";
      setError(message);
      throw cause;
    } finally {
      setLoading(false);
    }
  }, []);

  const signOut = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const { error: signOutError } = await getSupabaseClient().auth.signOut();
      if (signOutError) throw signOutError;
      clearUserWorkspaceCaches();
      const guest = await ensureSession();
      synchronizeWorkspaceOwner(guest.user.id, true);
      setSession(guest);
    } finally {
      setLoading(false);
    }
  }, []);

  const value = useMemo<AuthContextValue>(() => ({
    session,
    loading,
    error,
    isGuest: sessionIsGuest(session),
    email: sessionIsGuest(session) ? null : session?.user.email ?? null,
    permissions: loading ? [] : currentSessionPermissions(session, verifiedPermissions),
    signIn: (email, password) => authenticate("signIn", email, password),
    signUp: (email, password) => authenticate("signUp", email, password),
    signOut,
    clearError: () => setError(null),
  }), [authenticate, error, loading, session, signOut, verifiedPermissions]);

  return <AuthContext.Provider value={value}>{loading && !session ? <div className="grid min-h-dvh place-items-center text-sm text-muted-foreground">Starting secure Guest session…</div> : <Fragment key={session?.user.id ?? "no-session"}>{children}</Fragment>}</AuthContext.Provider>;
}

export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used within AuthProvider");
  return value;
}
