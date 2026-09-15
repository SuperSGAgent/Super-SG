"use client";

import type { Session } from "@supabase/supabase-js";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { claimGuestHistory, ensureSession, getSupabaseClient, sessionIsGuest } from "@/lib/auth-client";
import { clearUserWorkspaceCaches, synchronizeWorkspaceOwner } from "@/lib/task-cache";

type AuthContextValue = {
  session: Session | null;
  loading: boolean;
  error: string | null;
  isGuest: boolean;
  email: string | null;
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

  useEffect(() => {
    let active = true;
    ensureSession()
      .then((value) => { if (active) { synchronizeWorkspaceOwner(value.user.id); setSession(value); } })
      .catch(() => { if (active) setError("Guest access is temporarily unavailable."); })
      .finally(() => { if (active) setLoading(false); });
    const { data } = getSupabaseClient().auth.onAuthStateChange((_event, value) => {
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
      synchronizeWorkspaceOwner(result.data.session.user.id, true);
      setSession(result.data.session);
    } catch (cause) {
      preserveTransition.current = false;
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
    signIn: (email, password) => authenticate("signIn", email, password),
    signUp: (email, password) => authenticate("signUp", email, password),
    signOut,
    clearError: () => setError(null),
  }), [authenticate, error, loading, session, signOut]);

  return <AuthContext.Provider value={value}>{loading && !session ? <div className="grid min-h-dvh place-items-center text-sm text-muted-foreground">Starting secure Guest session…</div> : children}</AuthContext.Provider>;
}

export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used within AuthProvider");
  return value;
}
