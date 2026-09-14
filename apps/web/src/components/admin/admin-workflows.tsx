"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { RefreshCw, StopCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { cancelWorkflowToolRun, listWorkflowToolRuns, type WorkflowToolRun, type WorkflowToolStatus } from "@/lib/admin-workflow-api";

const FILTERS: Array<{ label: string; value: "all" | WorkflowToolStatus }> = [
  { label: "All", value: "all" },
  { label: "Needs attention", value: "retryable" },
  { label: "Queued", value: "queued" },
  { label: "Running", value: "running" },
  { label: "Failed", value: "failed" },
  { label: "Stale", value: "stale" },
];
const CANCELLABLE = new Set<WorkflowToolStatus>(["queued", "running", "retryable"]);

function statusStyle(status: WorkflowToolStatus) {
  if (status === "succeeded") return "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300";
  if (status === "failed") return "border-destructive/30 bg-destructive/5 text-destructive";
  if (status === "retryable" || status === "stale") return "border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300";
  return "bg-muted text-muted-foreground";
}

export function AdminWorkflows() {
  const [items, setItems] = useState<WorkflowToolRun[]>([]);
  const [filter, setFilter] = useState<"all" | WorkflowToolStatus>("all");
  const [loading, setLoading] = useState(true);
  const [pendingId, setPendingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true); setError(null);
    try { setItems(await listWorkflowToolRuns(filter === "all" ? undefined : filter)); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Workflow runs could not be loaded."); }
    finally { setLoading(false); }
  }, [filter]);

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(timer);
  }, [load]);

  const counts = useMemo(() => ({
    active: items.filter((item) => ["queued", "running", "retryable"].includes(item.status)).length,
    failed: items.filter((item) => item.status === "failed").length,
    stale: items.filter((item) => item.status === "stale").length,
  }), [items]);

  async function cancel(item: WorkflowToolRun) {
    if (!window.confirm(`Cancel ${item.toolName} for task ${item.taskId}?`)) return;
    setPendingId(item.id); setError(null);
    try { await cancelWorkflowToolRun(item.id); await load(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Workflow tool run could not be cancelled."); }
    finally { setPendingId(null); }
  }

  return <section className="space-y-5" aria-labelledby="workflow-operations-heading">
    <div className="grid gap-3 sm:grid-cols-3">
      <Card><CardContent className="p-4"><p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Active / retryable</p><p className="mt-2 text-2xl font-semibold">{counts.active}</p></CardContent></Card>
      <Card><CardContent className="p-4"><p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Failed</p><p className="mt-2 text-2xl font-semibold">{counts.failed}</p></CardContent></Card>
      <Card><CardContent className="p-4"><p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Stale results</p><p className="mt-2 text-2xl font-semibold">{counts.stale}</p></CardContent></Card>
    </div>
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div><h2 id="workflow-operations-heading" className="text-xl font-semibold">Durable tool queue</h2><p className="mt-1 max-w-3xl text-sm leading-6 text-muted-foreground">Inspect bounded tool attempts. Stale results remain auditable and never overwrite newer preference revisions.</p></div>
      <Button variant="outline" disabled={loading} onClick={() => void load()}><RefreshCw className={`size-4 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />Refresh</Button>
    </div>
    <div className="flex max-w-full gap-2 overflow-x-auto pb-1">{FILTERS.map((item) => <Button key={item.value} className="shrink-0" variant={filter === item.value ? "default" : "outline"} onClick={() => setFilter(item.value)}>{item.label}</Button>)}</div>
    {error && <p role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">{error}</p>}
    {!loading && !items.length && <Card><CardContent className="p-8 text-center"><p className="font-medium">No tool runs in this view</p><p className="mt-1 text-sm text-muted-foreground">The queue is empty or no records match the selected status.</p></CardContent></Card>}
    <div className="grid min-w-0 gap-4 lg:grid-cols-2">{items.map((item) => <Card key={item.id} className="min-w-0 overflow-hidden">
      <CardHeader className="space-y-3"><div className="flex flex-wrap items-start justify-between gap-2"><CardTitle className="break-words text-base">{item.toolName}</CardTitle><span className={`rounded-full border px-2 py-0.5 text-xs font-medium ${statusStyle(item.status)}`}>{item.status}</span></div><p className="break-all font-mono text-xs text-muted-foreground">{item.id}</p></CardHeader>
      <CardContent className="space-y-3 text-sm"><dl className="grid min-w-0 grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-2"><dt>Phase</dt><dd className="break-words">{item.phase}</dd><dt>Attempts</dt><dd>{item.attemptCount} / {item.maxAttempts}</dd><dt>Revision fence</dt><dd>{item.expectedPreferenceRevision} → {item.resultPreferenceRevision ?? "pending"}</dd><dt>Task</dt><dd className="break-all font-mono text-xs">{item.taskId}</dd><dt>Workflow</dt><dd className="break-all font-mono text-xs">{item.runId}</dd><dt>Updated</dt><dd>{new Date(item.updatedAt).toLocaleString()}</dd>{item.errorCode && <><dt>Error</dt><dd className="break-words text-destructive">{item.errorCode}</dd></>}</dl>{CANCELLABLE.has(item.status) && <Button variant="destructive" disabled={pendingId !== null} onClick={() => void cancel(item)}><StopCircle className="size-4" aria-hidden="true" />{pendingId === item.id ? "Cancelling…" : "Cancel tool run"}</Button>}</CardContent>
    </Card>)}</div>
  </section>;
}
