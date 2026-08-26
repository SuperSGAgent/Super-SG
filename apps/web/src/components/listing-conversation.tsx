"use client";

import { useRef, useState } from "react";
import { AlertCircle, CheckCircle2, LoaderCircle, Search, Send } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { sendListingConversationTurn, type ConversationResponse, type DraftListing } from "@/lib/listing-conversation-api";
import { sendMatchingTurn, type MatchingResponse, type RequirementState } from "@/lib/matching-conversation-api";

function labelFor(field: string) { return field.replaceAll("_", " ").replace("sgd", "SGD"); }

function MatchingMode({ onBack }: { onBack: () => void }) {
  const conversationId = useRef<string | null>(null);
  const [state, setState] = useState<RequirementState | null>(null);
  const [message, setMessage] = useState("");
  const [response, setResponse] = useState<MatchingResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit() {
    const text = message.trim();
    if (!text || busy) return;
    conversationId.current ??= globalThis.crypto.randomUUID();
    setBusy(true); setError(null);
    try {
      const next = await sendMatchingTurn(conversationId.current, (state?.last_turn_revision ?? 0) + 1, text, state);
      setState(next.state); setResponse(next); setMessage("");
    } catch (cause) {
      const detail = cause instanceof Error ? cause.message : "Rental search could not continue.";
      setError(detail === "MATCHING.STALE_TURN" ? "This search turn is stale. Start the search again." : detail);
    } finally { setBusy(false); }
  }

  return <Card aria-labelledby="conversation-intake-title">
    <CardHeader><div className="flex items-start justify-between gap-3"><div><CardTitle id="conversation-intake-title">Find rentals by chat</CardTitle><CardDescription>Share your needs. Hard limits stay hard; preferences only improve ranking.</CardDescription></div><Button type="button" variant="outline" size="sm" onClick={onBack}>Create a listing</Button></div></CardHeader>
    <CardContent className="space-y-4">
      <label htmlFor="listing-chat-message" className="block text-sm font-medium">Rental requirements</label>
      <textarea id="listing-chat-message" value={message} onChange={(event) => setMessage(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); void submit(); } }} rows={3} maxLength={4000} placeholder="例如：我想找两房，最多3200，最好有家具，想住Tampines" className="w-full resize-y rounded-lg border border-input bg-background px-3 py-2 text-sm shadow-soft placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/25" disabled={busy} />
      <Button type="button" onClick={() => void submit()} disabled={busy || !message.trim()}>{busy ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : <Search aria-hidden="true" />}Search rentals</Button>
      {error && <div role="alert" className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive"><AlertCircle className="mr-2 inline size-4" aria-hidden="true" />{error}</div>}
      {response?.question && <div role="status" className="rounded-lg border bg-muted/40 p-3 text-sm">{response.question}</div>}
      {response?.action === "NO_MATCHES" && <div role="status" className="rounded-lg border p-3 text-sm">No listings match the hard constraints.</div>}
      {response?.matches.length ? <ol aria-label="Rental matches" className="space-y-3">{response.matches.map((match) => <li key={match.listing_id} className="rounded border p-3"><p className="font-medium">#{match.rank} {match.title ?? "Rental listing"} — {match.match_score}% match</p><p className="text-sm">{match.monthly_rent_sgd ? `S$${match.monthly_rent_sgd}/month` : "Rent unavailable"}{match.bedrooms != null ? ` · ${match.bedrooms}BR` : ""}{match.furnished_status ? ` · ${match.furnished_status}` : ""}</p><ul className="mt-1 text-sm text-muted-foreground">{match.reasons.map((reason) => <li key={reason}>• {reason}</li>)}</ul></li>)}</ol> : null}
    </CardContent>
  </Card>;
}

export function ListingConversation() {
  const [mode, setMode] = useState<"listing" | "matching">("listing");
  const conversationId = useRef<string | null>(null);
  const [draft, setDraft] = useState<DraftListing | null>(null);
  const [message, setMessage] = useState("");
  const [response, setResponse] = useState<ConversationResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit() {
    const text = message.trim();
    if (!text || busy) return;
    conversationId.current ??= globalThis.crypto.randomUUID();
    setBusy(true); setError(null);
    try {
      const next = await sendListingConversationTurn(conversationId.current, (draft?.revision ?? 0) + 1, text, draft);
      setDraft(next.draft); setResponse(next); setMessage("");
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Listing intake could not continue."); }
    finally { setBusy(false); }
  }

  if (mode === "matching") return <MatchingMode onBack={() => setMode("listing")} />;
  return <Card aria-labelledby="conversation-intake-title">
    <CardHeader><div className="flex items-start justify-between gap-3"><div><CardTitle id="conversation-intake-title">Create a rental listing by chat</CardTitle><CardDescription>Share the facts you know. We will ask only for important missing details, then show a summary before saving.</CardDescription></div><Button type="button" variant="outline" size="sm" onClick={() => setMode("matching")}>Find rentals</Button></div></CardHeader>
    <CardContent className="space-y-4">
      <label htmlFor="listing-chat-message" className="block text-sm font-medium">Listing details</label>
      <textarea id="listing-chat-message" value={message} onChange={(event) => setMessage(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); void submit(); } }} rows={3} maxLength={8000} placeholder="例如：Tampines，月租 3200，两房，家具齐全，下个月入住" className="w-full resize-y rounded-lg border border-input bg-background px-3 py-2 text-sm shadow-soft placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/25" disabled={busy} />
      <Button type="button" onClick={() => void submit()} disabled={busy || !message.trim()}>{busy ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : <Send aria-hidden="true" />}Send details</Button>
      {error && <div role="alert" className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive"><AlertCircle className="mr-2 inline size-4" aria-hidden="true" />{error}</div>}
      {response?.question && <div role="status" className="rounded-lg border bg-muted/40 p-3 text-sm"><p className="font-medium">One detail is still needed</p><p className="mt-1 text-muted-foreground">{response.question}</p></div>}
      {response?.action === "CONFIRMATION" && <div role="status" className="rounded-lg border border-primary/30 bg-primary/5 p-3 text-sm"><p className="font-medium">Please review before saving</p><dl className="mt-2 grid gap-1 sm:grid-cols-2">{Object.entries(response.summary).map(([field, value]) => <div key={field}><dt className="inline text-muted-foreground">{labelFor(field)}: </dt><dd className="inline font-medium">{typeof value === "object" ? JSON.stringify(value) : String(value)}</dd></div>)}</dl><p className="mt-3 text-muted-foreground">Reply “保存” or “save” to persist this listing.</p></div>}
      {response?.action === "SAVED" && <div role="status" className="rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-3 text-sm"><CheckCircle2 className="mr-2 inline size-4 text-emerald-600" aria-hidden="true" />Listing saved and available in Rentals.</div>}
      {response?.action === "VALIDATION_ERROR" && <div role="alert" className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive">The listing did not pass validation. Correct the details and try again.</div>}
    </CardContent>
  </Card>;
}
