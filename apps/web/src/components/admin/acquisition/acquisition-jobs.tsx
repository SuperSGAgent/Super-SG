"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { acquisitionExecutorLabel, controlAcquisitionJob, createAcquisitionJob, listAcquisitionJobs, type AcquisitionJob, type JobControlAction, type JobStatus } from "@/lib/acquisition-api";

const ACTIVE_STATUSES = new Set<JobStatus>(["queued", "running", "retryable"]);
const TERMINAL_STATUSES: JobStatus[] = ["completed", "failed", "cancelled"];
function display(value: unknown): string { return value === undefined || value === null ? "—" : String(value); }
function statusStyle(status: JobStatus) {
  if (status === "completed") return "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300";
  if (status === "failed" || status === "cancelled") return "border-destructive/30 bg-destructive/5 text-destructive";
  return "border-blue-500/30 bg-blue-500/10 text-blue-700 dark:text-blue-300";
}

export function AcquisitionJobs({ initialJobs, onJobsChange, onError, onResultsChanged, onViewResults }: { initialJobs: AcquisitionJob[]; onJobsChange: (jobs: AcquisitionJob[]) => void; onError: (message: string | null) => void; onResultsChanged: () => void; onViewResults: (jobId: string) => void }) {
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const previousStatuses = useRef(new Map<string, JobStatus>());
  const load = useCallback(async () => {
    try {
      const next = await listAcquisitionJobs();
      const completedNow = next.some((job) => job.status === "completed" && previousStatuses.current.get(job.id) !== "completed");
      previousStatuses.current = new Map(next.map((job) => [job.id, job.status]));
      onJobsChange(next); if (completedNow) onResultsChanged(); setError(null);
    } catch (cause) { const message = cause instanceof Error ? cause.message : "Jobs could not be refreshed."; setError(message); onError(message); }
  }, [onError, onJobsChange, onResultsChanged]);
  useEffect(() => { const initial = window.setTimeout(() => void load(), 0); const timer = window.setInterval(() => void load(), 2000); return () => { window.clearTimeout(initial); window.clearInterval(timer); }; }, [load]);
  async function act(job: AcquisitionJob, action: JobControlAction) { setPending(job.id); try { await controlAcquisitionJob(job.id, action); await load(); } catch (cause) { const message = cause instanceof Error ? cause.message : "Job control failed."; setError(message); onError(message); } finally { setPending(null); } }
  async function repeat(job: AcquisitionJob) { setPending(job.id); try { await createAcquisitionJob({ sourceId: job.sourceId, snapshot: job.sourceSnapshot, parameters: job.parameters }); await load(); } catch (cause) { const message = cause instanceof Error ? cause.message : "The exact window could not be repeated."; setError(message); onError(message); } finally { setPending(null); } }

  return <section aria-labelledby="jobs-heading" className="space-y-5">
    <div className="flex flex-wrap items-end justify-between gap-3"><div className="max-w-3xl"><h2 id="jobs-heading" className="text-xl font-semibold">Collection history</h2><p className="mt-1 text-sm leading-6 text-muted-foreground">Track coverage, publication filtering, and resumable progress. Recent jobs are restored after navigation; active jobs refresh every two seconds. Re-running creates a new job with the current parser and the same frozen window; historical snapshots are preserved.</p></div><Button variant="outline" onClick={() => void load()}>Refresh now</Button></div>
    {error && <p role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">{error}</p>}
    {initialJobs.length === 0 && <p>No acquisition job has been created yet.</p>}
    <div className="grid gap-4">{initialJobs.map((job) => <Card key={job.id} className="overflow-hidden"><CardHeader className="border-b bg-muted/20"><CardTitle className="flex flex-wrap items-center justify-between gap-3 text-base"><span className="min-w-0 break-all font-mono">{job.id}</span><span className={`rounded-full border px-3 py-1 text-xs font-semibold ${statusStyle(job.status)}`}>{job.status}{ACTIVE_STATUSES.has(job.status) ? " · live" : ""}</span></CardTitle></CardHeader><CardContent className="space-y-4 p-4 sm:p-5">
      <div className="flex flex-wrap gap-2 text-xs"><span className="rounded-full border px-2.5 py-1">{job.parameters.mode === "inventory_reconciliation" ? "Inventory reconciliation" : "Publication window"}</span><span className="rounded-full border px-2.5 py-1">{acquisitionExecutorLabel(job.sourceSnapshot.executorMode)}</span>{job.checkpoint.coverageComplete === true && <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-emerald-700 dark:text-emerald-300">Complete coverage</span>}{job.checkpoint.coverageComplete === false && <span className="rounded-full border border-amber-500/30 bg-amber-500/10 px-2.5 py-1 text-amber-700 dark:text-amber-300">Partial coverage</span>}</div>
      {job.parameters.mode === "incremental" && <p className="text-sm text-muted-foreground">Published {job.parameters.publishedFrom ? new Date(job.parameters.publishedFrom).toLocaleString() : "from source start"} → {job.parameters.publishedTo ? new Date(job.parameters.publishedTo).toLocaleString() : "open ended"}</p>}
      <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-10"><Metric label="Unique in window" value={job.checkpoint.itemCount ?? 0} /><Metric label="Observed now" value={job.checkpoint.observedItemCount ?? job.checkpoint.itemCount ?? 0} /><Metric label="Recovered evidence" value={job.checkpoint.cachedInWindowCount ?? 0} /><Metric label="Duplicates removed" value={job.checkpoint.duplicateExcludedCount ?? job.checkpoint.duplicateSuppressedCount ?? 0} /><Metric label="Listing photos" value={job.checkpoint.mediaKeptCount ?? 0} /><Metric label="Media removed" value={job.checkpoint.mediaFilteredCount ?? 0} /><Metric label="Date filtered" value={job.checkpoint.filteredOutCount ?? 0} /><Metric label="Pages" value={`${display(job.checkpoint.pageCount ?? 0)} / ${job.parameters.pageLimit ?? "Unlimited"}`} /><Metric label="Stable passes" value={`${display(job.checkpoint.stablePasses ?? 0)} / ${job.parameters.stabilityPasses ?? 2}`} /><Metric label="Attempts" value={job.attemptCount ?? 0} /></dl>
      {typeof job.checkpoint.mediaFilterReasons === "object" && job.checkpoint.mediaFilterReasons !== null && <p className="break-words text-xs text-muted-foreground">Media filter: {Object.entries(job.checkpoint.mediaFilterReasons as Record<string, unknown>).map(([reason, count]) => `${reason.replaceAll(/([A-Z])/g, " $1").toLowerCase()} ${count}`).join(" · ")}</p>}
      <p className="break-all text-xs leading-5 text-muted-foreground">{job.sourceSnapshot.startUrl} · parser {job.sourceSnapshot.parserVersion}</p>
      {job.lastErrorCode && <p role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">{job.lastErrorCode}: {job.lastErrorDetail ?? "No additional detail."}</p>}
      <div className="flex flex-wrap gap-2">{TERMINAL_STATUSES.includes(job.status) && <Button variant="outline" onClick={() => onViewResults(job.id)}>View results</Button>}{TERMINAL_STATUSES.includes(job.status) && <Button variant="outline" disabled={pending !== null} onClick={() => void repeat(job)}>{pending === job.id ? "Starting…" : "Re-run window with current parser"}</Button>}{job.status === "running" && <Button variant="outline" disabled={pending === job.id} onClick={() => act(job, "pause")}>Pause</Button>}{job.status === "paused" && <Button variant="outline" disabled={pending === job.id} onClick={() => act(job, "resume")}>Resume</Button>}{(["queued", "running", "paused", "retryable"] as JobStatus[]).includes(job.status) && <Button variant="destructive" disabled={pending === job.id} onClick={() => act(job, "cancel")}>Cancel</Button>}</div>
    </CardContent></Card>)}</div>
  </section>;
}

function Metric({ label, value }: { label: string; value: unknown }) { return <div className="rounded-lg border bg-background p-3"><dt className="text-xs text-muted-foreground">{label}</dt><dd className="mt-1 font-semibold tabular-nums">{display(value)}</dd></div>; }
