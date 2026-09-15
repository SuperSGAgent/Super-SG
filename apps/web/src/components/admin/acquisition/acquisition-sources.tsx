"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  createAcquisitionJob,
  importPropertyGuruRss,
  listAcquisitionSources,
  sourceJobDefaults,
  updateAcquisitionSourceSchedule,
  type AcquisitionJob,
  type AcquisitionSource,
  type CreateJobInput,
  type JobMode,
  type SourceScheduleInput,
} from "@/lib/acquisition-api";

function localInput(value?: string | null) {
  if (!value) return "";
  const date = new Date(value);
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 16);
}

function isoInput(value: string) { return value ? new Date(value).toISOString() : null; }

export function AcquisitionSources({ onError, onJobCreated }: { onError: (message: string | null) => void; onJobCreated: (job: AcquisitionJob) => void }) {
  const [sources, setSources] = useState<AcquisitionSource[]>([]);
  const [drafts, setDrafts] = useState<Record<string, CreateJobInput>>({});
  const [scheduleDrafts, setScheduleDrafts] = useState<Record<string, SourceScheduleInput>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const [pendingSchedule, setPendingSchedule] = useState<string | null>(null);
  const [rssFile, setRssFile] = useState<File | null>(null);
  const [rssAcknowledged, setRssAcknowledged] = useState(false);
  const [rssPending, setRssPending] = useState(false);

  const load = () => {
    setLoading(true); setError(null);
    listAcquisitionSources().then((value) => {
      setSources(value);
      setDrafts(Object.fromEntries(value.filter((source) => source.adapterKey !== "propertyguru_rss").map((source) => [source.id, sourceJobDefaults(source)])));
      setScheduleDrafts(Object.fromEntries(value.map((source) => [source.id, { enabled: source.scheduleEnabled ?? false, incrementalIntervalMinutes: source.incrementalIntervalMinutes ?? 30, reconciliationIntervalHours: source.reconciliationIntervalHours ?? 24 }])));
    }).catch((cause: unknown) => {
      const message = cause instanceof Error ? cause.message : "Sources could not be loaded.";
      setError(message); onError(message);
    }).finally(() => setLoading(false));
  };

  useEffect(() => { const timer = window.setTimeout(load, 0); return () => window.clearTimeout(timer); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  function updateParameters(sourceId: string, next: Partial<CreateJobInput["parameters"]>) {
    setDrafts((current) => ({ ...current, [sourceId]: { ...current[sourceId], parameters: { ...current[sourceId].parameters, ...next } } }));
  }

  async function run(source: AcquisitionSource) {
    const input = drafts[source.id]; if (!input) return;
    setPending(source.id); setError(null);
    try { onJobCreated(await createAcquisitionJob(input)); }
    catch (cause) { const message = cause instanceof Error ? cause.message : "Job could not be created."; setError(message); onError(message); }
    finally { setPending(null); }
  }

  async function saveSchedule(source: AcquisitionSource) {
    const input = scheduleDrafts[source.id]; if (!input) return;
    setPendingSchedule(source.id); setError(null);
    try {
      const updated = await updateAcquisitionSourceSchedule(source.id, input);
      setSources((current) => current.map((item) => item.id === source.id ? { ...item, ...updated } : item));
    } catch (cause) { const message = cause instanceof Error ? cause.message : "Schedule could not be saved."; setError(message); onError(message); }
    finally { setPendingSchedule(null); }
  }

  async function uploadPropertyGuruRss() {
    if (!rssFile || !rssAcknowledged) return;
    setRssPending(true); setError(null);
    try {
      if (rssFile.size > 2_000_000) throw new Error("RSS file must be 2 MB or smaller.");
      const job = await importPropertyGuruRss(rssFile.name, await rssFile.text());
      onJobCreated(job); setRssFile(null); setRssAcknowledged(false); load();
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : "PropertyGuru RSS could not be imported.";
      setError(message); onError(message);
    } finally { setRssPending(false); }
  }

  if (loading) return <p role="status">Loading approved sources…</p>;
  return <section aria-labelledby="sources-heading" className="space-y-5">
    <div className="max-w-3xl"><h2 id="sources-heading" className="text-xl font-semibold">Collection plan</h2><p className="mt-1 text-sm leading-6 text-muted-foreground">Collect a publication window for new inventory, or run a complete reconciliation to detect unavailable listings safely.</p></div>
    <Card className="overflow-hidden border-amber-500/30">
      <CardHeader className="border-b bg-amber-500/5"><CardTitle>PropertyGuru RSS · local learning import</CardTitle><CardDescription>Upload an XML file saved from PropertyGuru&apos;s official rental RSS. Super SG does not crawl listing pages or download their images.</CardDescription></CardHeader>
      <CardContent className="space-y-4 p-4 sm:p-6">
        <label className="block text-sm font-medium">Official RSS XML<input aria-label="PropertyGuru RSS XML" className="mt-2 block w-full rounded-md border bg-background px-3 py-2 text-sm" type="file" accept=".xml,.rss,application/rss+xml,application/xml,text/xml" onChange={(event) => setRssFile(event.target.files?.[0] ?? null)} /></label>
        <label className="flex items-start gap-2 text-sm leading-6"><input className="mt-1.5" type="checkbox" checked={rssAcknowledged} onChange={(event) => setRssAcknowledged(event.target.checked)} /><span>I confirm this upload is for personal, non-commercial local learning and follows the <a className="underline" href="https://www.propertyguru.com.sg/customer-service/rss-terms" target="_blank" rel="noreferrer">PropertyGuru RSS terms</a>.</span></label>
        <div className="flex flex-wrap items-center justify-between gap-3"><p className="text-xs text-muted-foreground">Maximum 2 MB / 500 items. Every entry must have a PropertyGuru HTTPS link and an address. Imported entries remain pending Review.</p><Button disabled={!rssFile || !rssAcknowledged || rssPending} onClick={uploadPropertyGuruRss}>{rssPending ? "Importing…" : "Import RSS snapshot"}</Button></div>
      </CardContent>
    </Card>
    {error && <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">{error} <Button variant="link" onClick={load}>Retry</Button></div>}
    {!error && sources.length === 0 && <p>No acquisition sources are configured.</p>}
    <div className="grid gap-5">{sources.map((source) => { const draft = drafts[source.id]; if (source.adapterKey === "propertyguru_rss") return <Card key={source.id} className="overflow-hidden"><CardHeader className="border-b bg-muted/30"><CardTitle>{source.name}</CardTitle><CardDescription>{source.allowedDomain} · upload-only · network collection disabled</CardDescription></CardHeader><CardContent className="p-4 text-sm leading-6 text-muted-foreground sm:p-6">Use the local RSS import panel above. Scheduled jobs, detail-page crawling and image collection are unavailable for this source.</CardContent></Card>; const localOnly = source.adapterKey === "rentinsingapore" || source.adapterKey === "hozuko"; return <Card key={source.id} className="overflow-hidden">
      <CardHeader className="border-b bg-muted/30"><div className="flex flex-wrap items-start justify-between gap-3"><div><CardTitle>{source.name}</CardTitle><CardDescription className="mt-1">{source.allowedDomain} · {source.adapterKey}</CardDescription></div><div className="rounded-full border bg-background px-3 py-1 text-xs font-medium">{source.enabled ? "Source active" : "Source disabled"}</div></div></CardHeader>
      <CardContent className="space-y-5 p-4 sm:p-6">{draft && <>
        {localOnly && <div className="rounded-xl border border-amber-500/30 bg-amber-500/5 p-4 text-sm leading-6"><p className="font-medium">Local learning source</p><p className="text-muted-foreground">Only approved public pages are collected at a minimum 2-second interval. Login, user profiles, contact endpoints, APIs and premium content are never accessed. Review is required before database import.{source.adapterKey === "rentinsingapore" && <> See the <a className="underline" href="https://info.rentinsingapore.com.sg/terms/" target="_blank" rel="noreferrer">source terms</a>.</>}</p></div>}
        {source.adapterKey === "hozuko" && <div className="rounded-xl border border-sky-500/30 bg-sky-500/5 p-4 text-sm leading-6"><p className="font-medium">Published sitemap only</p><p className="text-muted-foreground">Discovery is restricted to Hozuko&apos;s published rental sitemap and public rental pages. Search, API, login, registration, profiles and contact actions are blocked. Contacts are not retained. See the <a className="underline" href="https://www.hozuko.com/terms" target="_blank" rel="noreferrer">source terms</a> and <a className="underline" href="https://www.hozuko.com/robots.txt" target="_blank" rel="noreferrer">robots policy</a>.</p></div>}
        {scheduleDrafts[source.id] && source.adapterKey !== "hozuko" && <div className="rounded-xl border bg-muted/10 p-4"><div className="flex flex-wrap items-start justify-between gap-3"><div><h3 className="font-medium">Continuous collection</h3><p className="mt-1 text-xs leading-5 text-muted-foreground">Automatically overlap incremental windows and run periodic full-inventory reconciliation.</p></div><label className="flex items-center gap-2 text-sm font-medium"><input type="checkbox" checked={scheduleDrafts[source.id].enabled} onChange={(event) => setScheduleDrafts((current) => ({ ...current, [source.id]: { ...current[source.id], enabled: event.target.checked } }))} />Enabled</label></div><div className="mt-4 grid gap-3 sm:grid-cols-2"><label className="text-sm">Incremental interval (minutes)<input className="mt-1 w-full rounded-md border bg-background px-3 py-2" type="number" min={15} max={1440} value={scheduleDrafts[source.id].incrementalIntervalMinutes} onChange={(event) => setScheduleDrafts((current) => ({ ...current, [source.id]: { ...current[source.id], incrementalIntervalMinutes: Number(event.target.value) } }))} /></label><label className="text-sm">Reconciliation interval (hours)<input className="mt-1 w-full rounded-md border bg-background px-3 py-2" type="number" min={6} max={168} value={scheduleDrafts[source.id].reconciliationIntervalHours} onChange={(event) => setScheduleDrafts((current) => ({ ...current, [source.id]: { ...current[source.id], reconciliationIntervalHours: Number(event.target.value) } }))} /></label></div><div className="mt-3 flex flex-wrap items-center justify-between gap-3"><p className="text-xs text-muted-foreground">Next incremental: {source.nextIncrementalAt ? new Date(source.nextIncrementalAt).toLocaleString() : "after enabling"} · reconciliation: {source.nextReconciliationAt ? new Date(source.nextReconciliationAt).toLocaleString() : "after enabling"}</p><Button variant="outline" disabled={pendingSchedule !== null} onClick={() => saveSchedule(source)}>{pendingSchedule === source.id ? "Saving…" : "Save automation"}</Button></div></div>}
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(16rem,0.55fr)]">{source.adapterKey === "hozuko" ? <div className="rounded-lg border p-3 text-sm"><p className="font-medium">Bounded sitemap sample</p><p className="mt-1 text-xs text-muted-foreground">Manual incremental runs only. Inventory reconciliation and disappearance decisions are disabled because the public sitemap is not accepted as a complete inventory guarantee.</p></div> : <label className="text-sm font-medium">Collection mode<select className="mt-1.5 w-full rounded-md border bg-background px-3 py-2.5" value={draft.parameters.mode} onChange={(event) => updateParameters(source.id, { mode: event.target.value as JobMode })}><option value="incremental">New and updated listings</option><option value="inventory_reconciliation">Full inventory reconciliation</option></select></label>}<div className="rounded-lg border bg-muted/20 p-3 text-xs leading-5 text-muted-foreground"><p className="font-medium text-foreground">Source continuity</p><p>Discovery watermark: {source.discoveryWatermark ? new Date(source.discoveryWatermark).toLocaleString() : "Not established"}</p><p>Last full reconciliation: {source.lastCompleteReconciliationAt ? new Date(source.lastCompleteReconciliationAt).toLocaleString() : "Not completed"}</p></div></div>
        {source.adapterKey === "hozuko" ? <div className="rounded-xl border p-4 text-sm leading-6"><p className="font-medium">Bounded sample semantics</p><p className="text-muted-foreground">The sitemap&apos;s last-modified value orders discovery but is not treated as publication evidence. Each manual run is partial coverage and cannot drive disappearance decisions.</p></div> : draft.parameters.mode === "incremental" ? <div className="rounded-xl border p-4"><div className="mb-3"><h3 className="font-medium">Publication window</h3><p className="text-xs leading-5 text-muted-foreground">The submitted timestamps are frozen in the Job. The crawler repeats the ordered window until the eligible listing set converges.</p></div><div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-[1fr_1fr_9rem]"><label className="text-sm">Published from<input className="mt-1 w-full rounded-md border bg-background px-3 py-2" type="datetime-local" value={localInput(draft.parameters.publishedFrom)} onChange={(event) => updateParameters(source.id, { publishedFrom: isoInput(event.target.value) })} /></label><label className="text-sm">Published before<input className="mt-1 w-full rounded-md border bg-background px-3 py-2" type="datetime-local" value={localInput(draft.parameters.publishedTo)} onChange={(event) => updateParameters(source.id, { publishedTo: isoInput(event.target.value) })} /></label><label className="text-sm">Stable passes<input className="mt-1 w-full rounded-md border bg-background px-3 py-2" type="number" min={2} max={3} value={draft.parameters.stabilityPasses} onChange={(event) => updateParameters(source.id, { stabilityPasses: Number(event.target.value) })} /></label></div><div className="mt-3 flex items-start gap-2 rounded-lg bg-muted/40 p-3 text-xs leading-5 text-muted-foreground"><input className="mt-1" type="checkbox" checked={draft.parameters.strictPublicationWindow} onChange={(event) => updateParameters(source.id, { strictPublicationWindow: event.target.checked })} /><p><span className="font-medium text-foreground">Strict timestamp evidence.</span> Listings whose source only says “pinned” and provides no publication time are excluded and counted separately instead of making the result unstable.</p></div></div> : <div className="rounded-xl border border-amber-500/30 bg-amber-500/5 p-4 text-sm leading-6"><p className="font-medium">Full coverage required</p><p className="text-muted-foreground">Only a completed full-inventory run can count a missing listing. Two comparable omissions create a review item; no listing is physically deleted.</p></div>}
        <details className="rounded-xl border p-4"><summary className="cursor-pointer font-medium">Crawl safety and source details</summary><div className="mt-4 space-y-4"><label className="block text-sm">Start URL<input className="mt-1 w-full rounded-md border bg-background px-3 py-2" type="url" value={draft.snapshot.startUrl} readOnly={source.adapterKey === "hozuko"} onChange={(event) => setDrafts((current) => ({ ...current, [source.id]: { ...current[source.id], snapshot: { ...current[source.id].snapshot, startUrl: event.target.value } } }))} /></label><div className="grid gap-3 sm:grid-cols-3"><label className="text-sm">Item safety limit<input aria-label={`${source.name} item limit`} className="mt-1 w-full rounded-md border bg-background px-3 py-2" type="number" min={1} max={source.adapterKey === "hozuko" ? 20 : undefined} value={draft.parameters.itemLimit ?? ""} placeholder="Unlimited" onChange={(event) => updateParameters(source.id, { itemLimit: event.target.value ? Number(event.target.value) : null })} /></label><label className="text-sm">Page safety limit<input aria-label={`${source.name} page limit`} className="mt-1 w-full rounded-md border bg-background px-3 py-2" type="number" min={1} value={draft.parameters.pageLimit ?? ""} readOnly={source.adapterKey === "hozuko"} placeholder="Unlimited" onChange={(event) => updateParameters(source.id, { pageLimit: event.target.value ? Number(event.target.value) : null })} /></label><label className="text-sm">Interval (ms)<input aria-label={`${source.name} request interval`} className="mt-1 w-full rounded-md border bg-background px-3 py-2" type="number" min={localOnly ? 2000 : 250} max={60000} value={draft.parameters.requestIntervalMs} onChange={(event) => updateParameters(source.id, { requestIntervalMs: Number(event.target.value) })} /></label></div><p className="text-xs text-muted-foreground">{source.adapterKey === "hozuko" ? "Hozuko is fixed to one sitemap page and at most 20 listing details per manual run." : "Blank safety limits crawl every source page until exhaustion. Repeated pagination URLs still stop safely."} Adapter {draft.snapshot.adapterVersion} · parser {draft.snapshot.parserVersion} · {draft.snapshot.executorMode}</p></div></details>
      </>}<div className="flex flex-wrap items-center justify-between gap-3 border-t pt-4"><p className="text-xs text-muted-foreground">The submitted source snapshot and parameters remain immutable for auditability.</p><Button disabled={!source.enabled || pending !== null || !draft} onClick={() => run(source)}>{pending === source.id ? "Starting…" : draft?.parameters.mode === "inventory_reconciliation" ? "Start reconciliation" : "Collect publication window"}</Button></div></CardContent>
    </Card>; })}</div>
  </section>;
}
