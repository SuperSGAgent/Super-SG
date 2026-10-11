"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { requestMediaGrant, resetMediaSession, type MediaGrant } from "@/lib/media-api";

export function ProtectedMedia({ id, kind = "core", type = "image", alt, className, admin = false, retryable = true, videoControls = true }: {
  id?: string; kind?: "core" | "staged"; type?: "image" | "video"; alt: string; className?: string; admin?: boolean; retryable?: boolean; videoControls?: boolean;
}) {
  const auth = useAuth();
  const subject = auth.loading ? null : auth.session?.user.id ?? null;
  const identity = `${subject}:${admin}:${kind}:${id}`;
  const [loaded, setLoaded] = useState<{ identity: string; grant: MediaGrant | null } | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [blocked, setBlocked] = useState<string | null>(null);
  const [autoRetry, setAutoRetry] = useState<string | null>(null);
  useEffect(() => {
    resetMediaSession(subject);
    if (!subject || !id || blocked === identity) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const load = async (refresh = false) => {
      const grant = await requestMediaGrant({ id, kind }, subject, admin, refresh);
      if (!active) return;
      setLoaded({ identity, grant });
      if (grant?.expires_at) timer = setTimeout(() => { void load(true); }, Math.max(1000, Date.parse(grant.expires_at) - Date.now() - 5000));
    };
    void load(attempt > 0);
    return () => { active = false; clearTimeout(timer); };
  }, [subject, id, kind, admin, identity, attempt, blocked]);
  const grant = loaded?.identity === identity ? loaded.grant : null;
  function failed() {
    setLoaded({ identity, grant: null });
    if (autoRetry !== identity) { setAutoRetry(identity); setAttempt((value) => value + 1); }
    else setBlocked(identity);
  }
  if (!grant?.url) return <span className={`inline-flex min-h-16 flex-col items-center justify-center gap-1 bg-muted text-xs text-muted-foreground ${className ?? ""}`} role="status"><span>{loaded?.identity === identity || !id || !subject ? "媒体暂不可用" : "加载媒体…"}</span>{retryable && id && subject && <button type="button" className="underline" onClick={(event) => { event.stopPropagation(); setBlocked(null); setAttempt((value) => value + 1); }}>重试</button>}</span>;
  return type === "video"
    ? <video src={grant.url} controls={videoControls} preload="metadata" className={className} onError={failed} aria-label={alt} />
    // eslint-disable-next-line @next/next/no-img-element -- Private, short-lived runtime URL.
    : <img src={grant.url} alt={alt} className={className} onError={failed} referrerPolicy="no-referrer" />;
}
