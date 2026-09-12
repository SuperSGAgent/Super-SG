"use client";

import { useCallback, useEffect, useState } from "react";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { AcquisitionSources } from "./acquisition-sources";
import { AcquisitionJobs } from "./acquisition-jobs";
import { AcquisitionReview } from "./acquisition-review";
import { AcquisitionDrafts } from "./acquisition-drafts";
import type { AcquisitionJob } from "@/lib/acquisition-api";
import { AdminLLMProfiles } from "./admin-llm-profiles";

type View = "sources" | "jobs" | "review" | "drafts" | "ai-models";

export function AcquisitionWorkspace() {
  const [view, setView] = useState<View>("sources");
  const [authorizationError, setAuthorizationError] = useState<string | null>(null);
  const [jobs, setJobs] = useState<AcquisitionJob[]>([]);
  const [reviewRefreshKey, setReviewRefreshKey] = useState(0);
  const [reviewJobId, setReviewJobId] = useState<string | null>(null);
  const reportError = useCallback((message: string | null) => setAuthorizationError(message?.includes("not authorized") || message?.includes("token") ? message : null), []);
  const reportResultsChanged = useCallback(() => setReviewRefreshKey((value) => value + 1), []);

  useEffect(() => { document.title = "Listing acquisition administration"; }, []);

  return <>
    <PageHeader eyebrow="Administrator" title="Listing acquisition" description="Collect continuous source inventory, reconcile availability, and review every material change before promotion." />
    <main className="mx-auto w-full max-w-6xl space-y-6 px-4 pb-12" aria-label="Acquisition administration">
      {authorizationError && <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive">{authorizationError}</div>}
      <nav aria-label="Acquisition sections" className="flex max-w-full gap-2 overflow-x-auto border-b pb-3">
        {(["sources", "jobs", "review", "drafts", "ai-models"] as const).map((item) => <Button key={item} type="button" variant={view === item ? "default" : "ghost"} onClick={() => setView(item)}>{item === "ai-models" ? "AI models" : item[0].toUpperCase() + item.slice(1)}</Button>)}
      </nav>
      {view === "sources" && <AcquisitionSources onError={reportError} onJobCreated={(job) => { setJobs((current) => [job, ...current.filter((value) => value.id !== job.id)]); setView("jobs"); }} />}
      {view === "jobs" && <AcquisitionJobs initialJobs={jobs} onJobsChange={setJobs} onError={reportError} onResultsChanged={reportResultsChanged} onViewResults={(jobId) => { setReviewJobId(jobId); setView("review"); }} />}
      {view === "review" && <AcquisitionReview onError={reportError} refreshKey={reviewRefreshKey} jobId={reviewJobId} onClearJob={() => setReviewJobId(null)} />}
      {view === "drafts" && <AcquisitionDrafts onError={reportError} />}
      {view === "ai-models" && <AdminLLMProfiles onError={reportError} />}
    </main>
  </>;
}
