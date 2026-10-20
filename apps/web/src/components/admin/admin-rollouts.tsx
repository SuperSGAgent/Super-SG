"use client";

import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { advanceAgentRollout, createAgentRollout, listAgentReleases, listAgentRollouts, rollbackAgentRollout, type AgentRelease, type AgentRollout } from "@/lib/admin-llm-api";

export function AdminRollouts() {
  const [releases, setReleases] = useState<AgentRelease[]>([]);
  const [rollouts, setRollouts] = useState<AgentRollout[]>([]);
  const [releaseId, setReleaseId] = useState("");
  const [taskIds, setTaskIds] = useState("");
  const [reason, setReason] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setPending(true); setError(null);
    try { const [nextReleases, nextRollouts] = await Promise.all([listAgentReleases(), listAgentRollouts()]); setReleases(nextReleases); setRollouts(nextRollouts); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Rollout state could not be loaded."); }
    finally { setPending(false); }
  }, []);
  useEffect(() => { const timer = window.setTimeout(() => void load(), 0); return () => window.clearTimeout(timer); }, [load]);
  async function act(action: () => Promise<unknown>) { setPending(true); setError(null); try { await action(); await load(); } catch (cause) { setError(cause instanceof Error ? cause.message : "Rollout action failed."); setPending(false); } }
  const scopedTasks = taskIds.split(/[\s,]+/).map((item) => item.trim()).filter(Boolean);

  return <section className="min-w-0 space-y-4">
    <div className="flex flex-wrap items-end justify-between gap-3"><div><h2 className="text-xl font-semibold">Shadow and canary delivery</h2><p className="mt-1 text-sm text-muted-foreground">Offline-qualified releases progress through explicitly scoped shadow, canary and production gates. User data is never rolled back.</p></div><Button variant="outline" disabled={pending} onClick={() => void load()}><RefreshCw className={`size-4 ${pending ? "animate-spin" : ""}`} />Refresh</Button></div>
    <p className="text-sm text-muted-foreground">A valid model response is not proof of successful tools or safe recommendations. Shadow checks cover generation only; unmeasured execution quality remains unknown and blocks production advancement.</p>
    {error && <p role="alert" className="rounded border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">{error}</p>}
    <Card><CardHeader><CardTitle>Start authorized shadow</CardTitle></CardHeader><CardContent className="grid gap-3 sm:grid-cols-2">
      <label className="text-sm">Staged release<select className="mt-1 w-full rounded border px-3 py-2" value={releaseId} onChange={(event) => setReleaseId(event.target.value)}><option value="">Select</option>{releases.filter((item) => item.status === "staged").map((item) => <option key={item.id} value={item.id}>{item.name} v{item.version}</option>)}</select></label>
      <label className="text-sm sm:col-span-2">Authorized task IDs<textarea className="mt-1 min-h-24 w-full rounded border px-3 py-2 font-mono text-xs" value={taskIds} onChange={(event) => setTaskIds(event.target.value)} placeholder="One task UUID per line" /></label>
      <label className="text-sm sm:col-span-2">Reason<input className="mt-1 w-full rounded border px-3 py-2" value={reason} onChange={(event) => setReason(event.target.value)} /></label>
      <div className="sm:col-span-2 flex justify-end"><Button disabled={pending || !releaseId || scopedTasks.length === 0 || reason.trim().length < 8} onClick={() => void act(() => createAgentRollout({ releaseId, authorizedTaskIds: scopedTasks, shadowPercent: 100, canaryPercent: 10, minimumSamples: 10, reason: reason.trim() }))}>Start shadow</Button></div>
      <p className="text-xs text-muted-foreground sm:col-span-2">The server records the actual Git SHA, database revision and provider; the browser cannot self-report deployment identity.</p>
      <p className="text-xs text-muted-foreground sm:col-span-2">Only listed tasks may be shadowed or canaried. Shadow output is discarded; only aggregate privacy-bounded evidence is stored.</p>
    </CardContent></Card>
    <div className="grid min-w-0 gap-3 lg:grid-cols-2">{rollouts.map((item) => <Card key={item.id} className="min-w-0 overflow-hidden"><CardHeader><CardTitle className="flex flex-wrap justify-between gap-2"><span>{item.phase.replace("_", " ").toUpperCase()}</span><span className="text-xs">{item.status.toUpperCase()}</span></CardTitle></CardHeader><CardContent className="space-y-2 text-sm"><p className="break-all font-mono text-xs">{item.id}</p><p>Provider: {item.provider} · scope: {item.authorizedTaskIds.length} task(s)</p><p>Shadow {item.shadowPercent}% · canary {item.canaryPercent}% · minimum {item.minimumSamples}</p><p className="break-all text-xs">SHA {item.sourceSha} · DB {item.databaseRevision}</p><pre className="max-h-40 overflow-auto whitespace-pre-wrap break-words rounded bg-muted p-2 text-xs">{JSON.stringify(item.metrics, null, 2)}</pre>{item.status === "running" && <div className="flex flex-wrap gap-2"><Button disabled={pending || reason.trim().length < 8} onClick={() => void act(() => advanceAgentRollout(item.id, reason.trim()))}>Advance gate</Button><Button variant="outline" disabled={pending || reason.trim().length < 8} onClick={() => void act(() => rollbackAgentRollout(item.id, reason.trim()))}>Rollback</Button></div>}</CardContent></Card>)}</div>
    {!rollouts.length && <p className="text-sm text-muted-foreground">No rollout history yet.</p>}
  </section>;
}
