"use client";

import { useCallback, useEffect, useState } from "react";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { AcquisitionSources } from "./acquisition-sources";
import { AcquisitionJobs } from "./acquisition-jobs";
import { AcquisitionReview } from "./acquisition-review";

type View = "sources" | "jobs" | "review";

export function AcquisitionWorkspace() {
  const [view, setView] = useState<View>("sources");
  const [authorizationError, setAuthorizationError] = useState<string | null>(null);
  const reportError = useCallback((message: string | null) => setAuthorizationError(message?.includes("not authorized") || message?.includes("token") ? message : null), []);

  useEffect(() => { document.title = "Listing acquisition administration"; }, []);

  return <>
    <PageHeader eyebrow="Administrator" title="Listing acquisition" description="Run bounded source collection jobs and explicitly review staged listings before promotion." />
    <main className="mx-auto w-full max-w-6xl space-y-6 px-4 pb-12" aria-label="Acquisition administration">
      {authorizationError && <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive">{authorizationError}</div>}
      <nav aria-label="Acquisition sections" className="flex gap-2 border-b pb-3">
        {(["sources", "jobs", "review"] as const).map((item) => <Button key={item} type="button" variant={view === item ? "default" : "ghost"} onClick={() => setView(item)}>{item[0].toUpperCase() + item.slice(1)}</Button>)}
      </nav>
      {view === "sources" && <AcquisitionSources onError={reportError} onJobCreated={() => setView("jobs")} />}
      {view === "jobs" && <AcquisitionJobs onError={reportError} />}
      {view === "review" && <AcquisitionReview onError={reportError} />}
    </main>
  </>;
}
