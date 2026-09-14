"use client";

import { useEffect, useMemo, useState } from "react";
import { Clock3, MapPin, Route } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  confirmCommuteDestination,
  listCommuteDestinations,
  listCommuteRoutes,
  queueCommuteBatch,
  resolveCommuteDestination,
  type CommuteDestination,
  type CommuteRoute,
} from "@/lib/commute-api";
import type { SearchSession } from "@/lib/search-api";

const BATCH_SIZE = 5;

function defaultDeparture() {
  const date = new Date(Date.now() + 24 * 60 * 60 * 1000);
  date.setHours(8, 30, 0, 0);
  const offset = date.getTimezoneOffset();
  return new Date(date.getTime() - offset * 60_000).toISOString().slice(0, 16);
}

export function CommuteEvidencePanel({
  session,
  listingIds,
  onRoutes,
}: {
  session: SearchSession;
  listingIds: string[];
  onRoutes: (routes: CommuteRoute[]) => void;
}) {
  const taskId = session.taskId;
  const preferenceRevision = session.preferenceRevision;
  const suggested = useMemo(
    () => session.constraints.find((item) => item.kind === "workplace")
      ?? session.constraints.find((item) => item.kind === "school"),
    [session.constraints],
  );
  const [rawText, setRawText] = useState(suggested?.value ?? "");
  const [destination, setDestination] = useState<CommuteDestination | null>(null);
  const [travelAt, setTravelAt] = useState(defaultDeparture);
  const [maxWalk, setMaxWalk] = useState(1000);
  const [maxTransfers, setMaxTransfers] = useState(2);
  const [offset, setOffset] = useState(0);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!taskId) return;
    let active = true;
    listCommuteDestinations(taskId)
      .then((items) => {
        if (!active) return;
        const item = items.find((entry) => entry.kind === "workplace" || entry.kind === "school") ?? items[0];
        if (item) {
          setDestination(item);
          setRawText(item.raw_text);
        }
      })
      .catch(() => undefined);
    listCommuteRoutes(taskId).then((items) => { if (active) onRoutes(items); }).catch(() => undefined);
    return () => { active = false; };
  }, [onRoutes, taskId]);

  if (!taskId || preferenceRevision == null) {
    return null;
  }
  const authoritativeTaskId = taskId;
  const authoritativePreferenceRevision = preferenceRevision;

  async function resolve() {
    setBusy(true); setError(null); setStatus(null);
    try {
      const item = await resolveCommuteDestination({
        taskId: authoritativeTaskId,
        preferenceRevision: authoritativePreferenceRevision,
        kind: suggested?.kind === "school" ? "school" : suggested?.kind === "workplace" ? "workplace" : "custom",
        rawText,
      });
      setDestination(item);
      setOffset(0);
      setStatus(item.ambiguous ? "Choose the exact destination before routing." : "Destination resolved from OneMap evidence.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Destination could not be resolved.");
    } finally { setBusy(false); }
  }

  async function confirm(index: number) {
    if (!destination) return;
    setBusy(true); setError(null);
    try {
      const item = await confirmCommuteDestination(
        destination.id,
        index,
        authoritativePreferenceRevision,
      );
      setDestination(item);
      setStatus("Destination confirmed. Route calculation is now enabled.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Destination could not be confirmed.");
    } finally { setBusy(false); }
  }

  async function calculate() {
    if (!destination || destination.ambiguous || destination.latitude == null) return;
    const batch = listingIds.slice(offset, offset + BATCH_SIZE);
    if (!batch.length) return;
    setBusy(true); setError(null);
    try {
      await queueCommuteBatch({
        taskId: authoritativeTaskId,
        preferenceRevision: authoritativePreferenceRevision,
        destinationId: destination.id,
        listingIds: batch,
        travelAt: new Date(travelAt).toISOString(),
        maxWalkDistanceM: maxWalk,
        maxTransfers,
      });
      setStatus(`Queued ${batch.length} ranked candidates. Waiting for evidence…`);
      for (let attempt = 0; attempt < 20; attempt += 1) {
        await new Promise((resolveDelay) => window.setTimeout(resolveDelay, 1000));
        const routes = await listCommuteRoutes(authoritativeTaskId);
        onRoutes(routes);
        const done = batch.filter((id) => routes.some((route) => route.listing_id === id)).length;
        if (done === batch.length) {
          setOffset((current) => current + batch.length);
          setStatus(`Verified ${done} routes. ${offset + batch.length < listingIds.length ? "Calculate the next ranked batch to expand coverage." : "All displayed candidates are covered."}`);
          return;
        }
      }
      setStatus("Route job is still running. Saved evidence will appear after refresh.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Route evidence could not be calculated.");
    } finally { setBusy(false); }
  }

  return <Card className="mb-6" aria-labelledby="commute-evidence-title">
    <CardHeader>
      <CardTitle id="commute-evidence-title" className="flex items-center gap-2 text-base"><Route className="size-4" />Verified public-transit commute</CardTitle>
      <CardDescription>Departure-time evidence is calculated in ranked batches of five. OneMap arrival-time routing is not documented, so the interface does not claim it.</CardDescription>
    </CardHeader>
    <CardContent className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <Input label="Destination" value={rawText} onChange={(event) => setRawText(event.target.value)} placeholder="Exact workplace or school address" />
        <Input label="Depart at (Singapore time)" type="datetime-local" value={travelAt} onChange={(event) => setTravelAt(event.target.value)} />
        <label className="space-y-1 text-sm"><span className="font-medium">Maximum walking distance</span><select className="h-10 w-full rounded-md border bg-background px-3" value={maxWalk} onChange={(event) => setMaxWalk(Number(event.target.value))}><option value={500}>500 m</option><option value={1000}>1 km</option><option value={1500}>1.5 km</option><option value={2000}>2 km</option></select></label>
        <label className="space-y-1 text-sm"><span className="font-medium">Maximum transfers</span><select className="h-10 w-full rounded-md border bg-background px-3" value={maxTransfers} onChange={(event) => setMaxTransfers(Number(event.target.value))}><option value={0}>Direct only</option><option value={1}>1 transfer</option><option value={2}>2 transfers</option><option value={3}>3 transfers</option></select></label>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" onClick={() => void resolve()} disabled={busy || rawText.trim().length < 2}><MapPin className="mr-2 size-4" />Resolve destination</Button>
        <Button onClick={() => void calculate()} disabled={busy || !destination || destination.ambiguous || destination.latitude == null || offset >= listingIds.length}><Clock3 className="mr-2 size-4" />{offset ? "Calculate next ranked batch" : "Calculate first ranked batch"}</Button>
      </div>
      {destination?.ambiguous && <div className="space-y-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900"><p className="font-medium">Multiple places match. Select the exact destination:</p>{destination.candidates.map((candidate, index) => <Button key={`${candidate.address}-${index}`} variant="outline" size="sm" className="mr-2 h-auto whitespace-normal text-left" onClick={() => void confirm(index)} disabled={busy}>{candidate.address}{candidate.postal_code ? ` · ${candidate.postal_code}` : ""}</Button>)}</div>}
      {status && <p role="status" className="text-sm text-muted-foreground">{status}</p>}
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <p className="text-xs text-muted-foreground">Private destination coordinates and route evidence are scoped to this task, expire from cache, and are never written to public listing facts.</p>
    </CardContent>
  </Card>;
}
