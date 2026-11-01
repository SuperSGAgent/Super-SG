"use client";

import { useEffect, useState, type FormEvent } from "react";
import { LogIn, LogOut, UserRound } from "lucide-react";
import { useAuth } from "@/components/auth-provider";

export function AccountMenu() {
  const auth = useAuth();
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<"signIn" | "signUp">("signIn");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  useEffect(() => {
    const requestSignIn = () => { auth.clearError(); setMode("signIn"); setOpen(true); };
    window.addEventListener("super-sg:sign-in", requestSignIn);
    return () => window.removeEventListener("super-sg:sign-in", requestSignIn);
  }, [auth]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      if (mode === "signIn") await auth.signIn(email, password);
      else await auth.signUp(email, password);
      setOpen(false);
      setPassword("");
    } catch { /* AuthProvider exposes the bounded error. */ }
  }

  if (!auth.isGuest && auth.session) {
    return <div className="relative flex min-w-0 max-w-full items-center gap-2">
      <div className="flex min-w-0 items-center gap-2">
        <span className="hidden max-w-48 truncate text-xs text-muted-foreground sm:block">{auth.email}</span>
        <button type="button" onClick={() => void auth.signOut()} disabled={auth.loading} className="inline-flex items-center gap-2 rounded-lg border px-3 py-2 text-sm font-medium hover:bg-muted disabled:opacity-50"><LogOut className="size-4" />Sign out</button>
      </div>
      {auth.error ? <div role="alert" className="absolute right-0 top-full z-50 mt-2 w-72 max-w-[calc(100vw-2rem)] rounded-lg border bg-card p-3 text-xs text-destructive shadow-lg">
        <p>{auth.error}</p>
        <button type="button" onClick={auth.clearError} className="mt-1 underline">Dismiss</button>
      </div> : null}
    </div>;
  }

  return <>
    <button type="button" onClick={() => { auth.clearError(); setOpen(true); }} className="inline-flex items-center gap-2 rounded-lg border bg-background px-3 py-2 text-sm font-medium hover:bg-muted"><UserRound className="size-4" /><span className="hidden sm:inline">Guest · Sign in</span><span className="sm:hidden">Guest</span></button>
    {open ? <div role="dialog" aria-modal="true" aria-labelledby="auth-title" className="fixed inset-0 z-50 grid place-items-center bg-black/45 p-4">
      <div className="w-full max-w-md rounded-2xl border bg-card p-6 shadow-xl">
        <div className="mb-5 flex items-start justify-between gap-4"><div><h2 id="auth-title" className="text-xl font-semibold">{mode === "signIn" ? "Sign in" : "Create account"}</h2><p className="mt-1 text-sm text-muted-foreground">Your current Guest tasks will move with you.</p></div><button type="button" onClick={() => setOpen(false)} className="rounded-lg px-2 py-1 text-sm hover:bg-muted">Close</button></div>
        <form onSubmit={submit} className="space-y-4">
          <label className="block text-sm font-medium">Email<input autoComplete="email" type="email" required value={email} onChange={(event) => setEmail(event.target.value)} className="mt-1 w-full rounded-lg border bg-background px-3 py-2" /></label>
          <label className="block text-sm font-medium">Password<input autoComplete={mode === "signIn" ? "current-password" : "new-password"} type="password" required minLength={8} value={password} onChange={(event) => setPassword(event.target.value)} className="mt-1 w-full rounded-lg border bg-background px-3 py-2" /><span className="mt-1 block text-xs text-muted-foreground">At least 8 characters with upper/lowercase letters and a number.</span></label>
          {auth.error ? <p role="alert" className="rounded-lg bg-destructive/10 px-3 py-2 text-sm text-destructive">{auth.error}</p> : null}
          <button disabled={auth.loading} className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2.5 text-sm font-semibold text-primary-foreground disabled:opacity-50"><LogIn className="size-4" />{auth.loading ? "Please wait…" : mode === "signIn" ? "Sign in" : "Create account"}</button>
        </form>
        <button type="button" onClick={() => { auth.clearError(); setMode(mode === "signIn" ? "signUp" : "signIn"); }} className="mt-4 w-full text-sm text-muted-foreground underline-offset-4 hover:underline">{mode === "signIn" ? "New here? Create an account" : "Already registered? Sign in"}</button>
      </div>
    </div> : null}
  </>;
}
