"use client";

import { useCallback, useEffect, useState } from "react";
import { RefreshCw, ShieldAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { getDataQuality, getGovernanceUsage, listAuditedTurns, listGovernanceAudit, listRuntimeControls, replayRun, rerunReadOnly, updateRuntimeControl, type AuditedTurn, type DataQuality, type GovernanceAudit, type RuntimeControl, type UsageSummary } from "@/lib/admin-governance-api";
import { AdminRollouts } from "@/components/admin/admin-rollouts";

export function AdminGovernance() {
  const [controls, setControls] = useState<RuntimeControl[]>([]);
  const [usage, setUsage] = useState<UsageSummary | null>(null);
  const [quality, setQuality] = useState<DataQuality | null>(null);
  const [turns, setTurns] = useState<AuditedTurn[]>([]);
  const [audit, setAudit] = useState<GovernanceAudit[]>([]);
  const [reason, setReason] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [replay, setReplay] = useState<string | null>(null);

  const load = useCallback(async () => {
    setPending(true); setError(null);
    try { const [nextControls, nextUsage, nextQuality, nextTurns, nextAudit] = await Promise.all([listRuntimeControls(), getGovernanceUsage(), getDataQuality(), listAuditedTurns(), listGovernanceAudit()]); setControls(nextControls); setUsage(nextUsage); setQuality(nextQuality); setTurns(nextTurns); setAudit(nextAudit); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Governance data could not be loaded."); }
    finally { setPending(false); }
  }, []);
  useEffect(() => { const timer = window.setTimeout(() => void load(), 0); return () => window.clearTimeout(timer); }, [load]);

  async function change(item: RuntimeControl, enabled: boolean, confirmToggle = true) {
    if (confirmToggle && !window.confirm(`${enabled ? "Enable" : "Disable"} ${item.controlKey}?`)) return;
    setPending(true); setError(null);
    try { await updateRuntimeControl(item.controlKey, { enabled, monthlyTokenBudget: item.monthlyTokenBudget, monthlyCostMicrousdBudget: item.monthlyCostMicrousdBudget, reason: reason.trim() }); await load(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Runtime control could not be changed."); setPending(false); }
  }

  async function showReplay(runId: string) { try { const result = await replayRun(runId); setReplay(JSON.stringify(result, null, 2)); } catch (cause) { setError(cause instanceof Error ? cause.message : "Replay could not be loaded."); } }
  async function rerun(runId: string) { setPending(true); try { const result = await rerunReadOnly(runId, reason.trim()); setReplay(`Created read-only run ${result.runId}\nSource run ${result.sourceRunId}\nNo write tools were replayed.`); await load(); } catch (cause) { setError(cause instanceof Error ? cause.message : "Read-only rerun failed."); } finally { setPending(false); } }

  return <div className="space-y-6">
    <div className="flex flex-wrap items-end justify-between gap-3"><div><h2 className="text-xl font-semibold">Quality and runtime controls</h2><p className="mt-1 text-sm text-muted-foreground">Separate emergency controls, bounded budgets, privacy-safe run evidence and read-only replay.</p></div><Button variant="outline" disabled={pending} onClick={() => void load()}><RefreshCw className={`size-4 ${pending ? "animate-spin" : ""}`} />Refresh</Button></div>
    {error && <p role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">{error}</p>}
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4"><Card><CardContent className="p-4"><p className="text-xs uppercase text-muted-foreground">Published listings</p><p className="mt-2 text-2xl font-semibold">{quality?.total ?? "—"}</p></CardContent></Card><Card><CardContent className="p-4"><p className="text-xs uppercase text-muted-foreground">Missing geo</p><p className="mt-2 text-2xl font-semibold">{quality?.missingGeo ?? "—"}</p></CardContent></Card><Card><CardContent className="p-4"><p className="text-xs uppercase text-muted-foreground">Monthly tokens</p><p className="mt-2 text-2xl font-semibold">{usage?.totalTokens ?? "—"}</p></CardContent></Card><Card><CardContent className="p-4"><p className="text-xs uppercase text-muted-foreground">Estimated cost</p><p className="mt-2 text-2xl font-semibold">{usage?.estimatedCostMicrousd == null ? "Unknown" : `${usage.estimatedCostMicrousd} µUSD`}</p></CardContent></Card></div>
    {quality && <Card><CardHeader><CardTitle>Data quality</CardTitle></CardHeader><CardContent className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-5">{[["Rent", quality.missingRent], ["Description", quality.missingDescription], ["Coordinates", quality.missingGeo], ["Postal code", quality.missingPostal], ["Media", quality.missingMedia]].map(([label, value]) => <div key={String(label)} className="rounded border p-3"><p className="text-muted-foreground">Missing {label}</p><strong className="text-lg">{value}</strong></div>)}</CardContent></Card>}
    <Card><CardHeader><CardTitle>Emergency controls and budget</CardTitle></CardHeader><CardContent className="space-y-3"><label className="block text-sm font-medium">Required reason<input value={reason} onChange={(event) => setReason(event.target.value)} className="mt-1 w-full rounded border px-3 py-2 font-normal" placeholder="At least 8 characters; recorded in audit" /></label><div className="grid min-w-0 gap-3 md:grid-cols-2">{controls.map((item) => <div key={item.controlKey} className="min-w-0 rounded border p-3 text-sm"><div className="flex flex-wrap items-center justify-between gap-2"><strong className="break-all">{item.controlKey}</strong><span className={item.enabled ? "text-emerald-700" : "text-destructive"}>{item.enabled ? "ENABLED" : "DISABLED"}</span></div><div className="mt-3 grid gap-2 sm:grid-cols-2"><label className="text-xs">Monthly token budget<input type="number" min="1" className="mt-1 w-full rounded border px-2 py-1.5 text-sm" value={item.monthlyTokenBudget ?? ""} placeholder="Unbounded" onChange={(event) => setControls((current) => current.map((control) => control.controlKey === item.controlKey ? { ...control, monthlyTokenBudget: event.target.value ? Number(event.target.value) : null } : control))} /></label><label className="text-xs">Monthly cost budget (µUSD)<input type="number" min="1" className="mt-1 w-full rounded border px-2 py-1.5 text-sm" value={item.monthlyCostMicrousdBudget ?? ""} placeholder="Unbounded" onChange={(event) => setControls((current) => current.map((control) => control.controlKey === item.controlKey ? { ...control, monthlyCostMicrousdBudget: event.target.value ? Number(event.target.value) : null } : control))} /></label></div><div className="mt-3 flex flex-wrap gap-2"><Button variant="outline" disabled={pending || reason.trim().length < 8} onClick={() => void change(item, item.enabled, false)}>Save budget</Button><Button variant={item.enabled ? "destructive" : "default"} disabled={pending || reason.trim().length < 8} onClick={() => void change(item, !item.enabled)}><ShieldAlert className="size-4" />{item.enabled ? "Emergency disable" : "Enable"}</Button></div></div>)}</div></CardContent></Card>
    <Card><CardHeader><CardTitle>Privacy-bounded turn audit</CardTitle></CardHeader><CardContent className="space-y-3">{turns.map((turn) => <div key={turn.turnId} className="min-w-0 rounded border p-3 text-sm"><div className="flex flex-wrap justify-between gap-2"><strong>Turn {turn.sequence} · {turn.runStatus ?? "unknown"}</strong><span>{turn.latencyMs ?? "—"} ms</span></div><p className="mt-1 break-all font-mono text-xs">Run {turn.workflowRunId ?? "none"}</p><p className="mt-1">Fields: {turn.changedFields.join(", ") || "none"} · Model: {turn.model} · Tokens: {turn.usage.total_tokens ?? "unknown"}</p><p className="mt-1 text-xs text-muted-foreground">Tools: {turn.tools.map((item) => `${item.name}:${item.status}`).join(", ") || "none"}. Raw messages and prompts are intentionally excluded.</p>{turn.workflowRunId && <div className="mt-2 flex flex-wrap gap-2"><Button variant="outline" onClick={() => void showReplay(turn.workflowRunId!)}>View recorded replay</Button><Button variant="outline" disabled={pending || reason.trim().length < 8} onClick={() => void rerun(turn.workflowRunId!)}>Create read-only rerun</Button></div>}</div>)}{!turns.length && <p className="text-sm text-muted-foreground">No accepted rental turns are available.</p>}</CardContent></Card>
    {replay && <Card><CardHeader><CardTitle>Read-only replay</CardTitle></CardHeader><CardContent><pre className="max-h-96 overflow-auto whitespace-pre-wrap break-words text-xs">{replay}</pre></CardContent></Card>}
    <Card><CardHeader><CardTitle>Governance audit</CardTitle></CardHeader><CardContent className="space-y-3">{audit.map((item) => <div key={item.id} className="rounded border p-3 text-sm"><div className="flex flex-wrap justify-between gap-2"><strong>{item.action.replaceAll("_", " ")}</strong><span className="text-xs">{new Date(item.createdAt).toLocaleString()}</span></div><p className="mt-1 break-words">{item.reason}</p><p className="mt-1 break-all font-mono text-xs text-muted-foreground">{item.targetType} · {item.targetId} · {item.actor}</p></div>)}{!audit.length && <p className="text-sm text-muted-foreground">No governance changes yet.</p>}</CardContent></Card>
    <AdminRollouts />
  </div>;
}
