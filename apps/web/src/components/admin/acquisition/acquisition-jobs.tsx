"use client";

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { controlAcquisitionJob, listAcquisitionJobs, listJobEvents, type AcquisitionJob, type JobEvent } from "@/lib/acquisition-api";

export function AcquisitionJobs({ onError }: { onError: (message: string | null) => void }) {
  const [jobs, setJobs] = useState<AcquisitionJob[]>([]);
  const [events, setEvents] = useState<Record<string, JobEvent[]>>({});
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const load = useCallback(async () => {
    try { setJobs(await listAcquisitionJobs()); setError(null); }
    catch (cause) { const message = cause instanceof Error ? cause.message : "Jobs could not be loaded."; setError(message); onError(message); }
  }, [onError]);
  useEffect(() => { void load(); const timer = window.setInterval(load, 5000); return () => window.clearInterval(timer); }, [load]);

  async function act(job: AcquisitionJob, action: "pause" | "resume" | "retry" | "cancel") {
    setPending(job.id);
    try { await controlAcquisitionJob(job.id, action); await load(); } catch (cause) { const message = cause instanceof Error ? cause.message : "Job control failed."; setError(message); onError(message); }
    finally { setPending(null); }
  }
  async function showEvents(jobId: string) {
    try { setEvents((current) => ({ ...current, [jobId]: [] })); const value = await listJobEvents(jobId); setEvents((current) => ({ ...current, [jobId]: value })); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Events could not be loaded."); }
  }

  return <section aria-labelledby="jobs-heading" className="space-y-4">
    <div className="flex items-end justify-between"><div><h2 id="jobs-heading" className="text-xl font-semibold">Jobs</h2><p className="text-sm text-muted-foreground">Status refreshes every five seconds.</p></div><Button variant="outline" onClick={load}>Refresh</Button></div>
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    {!error && jobs.length === 0 && <p>No acquisition jobs have been created.</p>}
    {jobs.map((job) => <Card key={job.id}><CardHeader><CardTitle className="flex justify-between"><span>Job {job.id}</span><span className="text-sm font-medium">{job.status}</span></CardTitle></CardHeader><CardContent className="space-y-3">
      <div className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-4"><span>Discovered: {job.discoveredCount}</span><span>Processed: {job.processedCount}</span><span>Accepted: {job.acceptedCount}</span><span>Failed: {job.failedCount}</span></div>
      {job.lastError && <p role="alert" className="rounded border border-destructive/30 p-2 text-sm text-destructive">{job.lastError}</p>}
      <div className="flex flex-wrap gap-2">
        {job.status === "running" && <Button variant="outline" disabled={pending === job.id} onClick={() => act(job, "pause")}>Pause</Button>}
        {(job.status === "paused" || job.status === "retryable") && <Button variant="outline" disabled={pending === job.id} onClick={() => act(job, job.status === "paused" ? "resume" : "retry")}>{job.status === "paused" ? "Resume" : "Retry"}</Button>}
        {(["queued", "running", "paused", "retryable"] as string[]).includes(job.status) && <Button variant="destructive" disabled={pending === job.id} onClick={() => act(job, "cancel")}>Cancel</Button>}
        <Button variant="ghost" onClick={() => showEvents(job.id)}>View event log</Button>
      </div>
      {events[job.id] && <ol aria-label={`Events for job ${job.id}`} className="space-y-1 border-l pl-4 text-sm">{events[job.id].length === 0 ? <li>Loading events…</li> : events[job.id].map((event) => <li key={event.id}><time>{new Date(event.createdAt).toLocaleString()}</time> · {event.type}: {event.message}</li>)}</ol>}
    </CardContent></Card>)}
  </section>;
}
