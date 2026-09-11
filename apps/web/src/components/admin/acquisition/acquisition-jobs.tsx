"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  controlAcquisitionJob,
  listAcquisitionJobs,
  type AcquisitionJob,
  type JobControlAction,
  type JobStatus,
} from "@/lib/acquisition-api";

const ACTIVE_STATUSES = new Set<JobStatus>(["queued", "running", "retryable"]);

function display(value: unknown): string {
  return value === undefined || value === null
    ? "—"
    : typeof value === "object" ? JSON.stringify(value) : String(value);
}

export function AcquisitionJobs({
  initialJobs,
  onJobsChange,
  onError,
  onResultsChanged,
  onViewResults,
}: {
  initialJobs: AcquisitionJob[];
  onJobsChange: (jobs: AcquisitionJob[]) => void;
  onError: (message: string | null) => void;
  onResultsChanged: () => void;
  onViewResults: (jobId: string) => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const previousStatuses = useRef(new Map<string, JobStatus>());

  const load = useCallback(async () => {
    try {
      const next = await listAcquisitionJobs();
      const completedNow = next.some((job) =>
        job.status === "completed" && previousStatuses.current.get(job.id) !== "completed"
      );
      previousStatuses.current = new Map(next.map((job) => [job.id, job.status]));
      onJobsChange(next);
      if (completedNow) onResultsChanged();
      setError(null);
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : "Jobs could not be refreshed.";
      setError(message);
      onError(message);
    }
  }, [onError, onJobsChange, onResultsChanged]);

  useEffect(() => {
    const initial = window.setTimeout(() => void load(), 0);
    const timer = window.setInterval(() => void load(), 2000);
    return () => { window.clearTimeout(initial); window.clearInterval(timer); };
  }, [load]);

  async function act(job: AcquisitionJob, action: JobControlAction) {
    setPending(job.id);
    try {
      await controlAcquisitionJob(job.id, action);
      await load();
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : "Job control failed.";
      setError(message);
      onError(message);
    } finally {
      setPending(null);
    }
  }

  return <section aria-labelledby="jobs-heading" className="space-y-4">
    <div className="flex items-end justify-between gap-3"><div><h2 id="jobs-heading" className="text-xl font-semibold">Jobs</h2><p className="text-sm text-muted-foreground">Queued and running jobs refresh every two seconds. Recent jobs are restored after reopening this page.</p></div><Button variant="outline" onClick={() => void load()}>Refresh now</Button></div>
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    {initialJobs.length === 0 && <p>No acquisition job has been created yet.</p>}
    {initialJobs.map((job) => <Card key={job.id}><CardHeader><CardTitle className="flex justify-between gap-3"><span className="break-all">Job {job.id}</span><span className="text-sm font-medium">{job.status}{ACTIVE_STATUSES.has(job.status) ? " · refreshing" : ""}</span></CardTitle></CardHeader><CardContent className="space-y-3"><dl className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-4"><div><dt>Processed</dt><dd>{display(job.checkpoint.itemCount ?? 0)}</dd></div><div><dt>Limit</dt><dd>{job.parameters.itemLimit}</dd></div><div><dt>Pages</dt><dd>{display(job.checkpoint.pageCount ?? 0)} / {job.parameters.pageLimit}</dd></div><div><dt>Attempts</dt><dd>{job.attemptCount ?? 0}</dd></div></dl><p className="break-all text-xs text-muted-foreground">{job.sourceSnapshot.startUrl} · parser {job.sourceSnapshot.parserVersion} · {job.sourceSnapshot.executorMode}</p><div className="rounded border p-2 text-sm"><span className="font-medium">Checkpoint: </span>{display(job.checkpoint)}</div>{job.lastErrorCode && <p role="alert" className="rounded border border-destructive/30 p-2 text-sm text-destructive">{job.lastErrorCode}: {job.lastErrorDetail ?? "No additional detail."}</p>}<div className="flex flex-wrap gap-2">{(["completed", "failed", "cancelled"] as JobStatus[]).includes(job.status) && <Button variant="outline" onClick={() => onViewResults(job.id)}>View results</Button>}{job.status === "running" && <Button variant="outline" disabled={pending === job.id} onClick={() => act(job, "pause")}>Pause</Button>}{job.status === "paused" && <Button variant="outline" disabled={pending === job.id} onClick={() => act(job, "resume")}>Resume</Button>}{(["queued", "running", "paused", "retryable"] as JobStatus[]).includes(job.status) && <Button variant="destructive" disabled={pending === job.id} onClick={() => act(job, "cancel")}>Cancel</Button>}</div></CardContent></Card>)}
  </section>;
}
