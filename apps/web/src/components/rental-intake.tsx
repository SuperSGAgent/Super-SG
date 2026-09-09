"use client";

import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AlertCircle, ArrowRight, LoaderCircle, Plus, Search, Sparkles, X } from "lucide-react";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { runSearch, saveSearchSession } from "@/lib/search-api";

type Kind = "budget" | "bedrooms" | "area" | "commute" | "moveIn" | "lease" | "property" | "pets";
type Constraint = { id: number; kind: Kind; value: string; strength: "hard" | "soft" };
type ResultState = "editing" | "loading" | "error";

const labels: Record<Kind, string> = { budget: "Budget", bedrooms: "Bedrooms", area: "Location / area", commute: "Commute", moveIn: "Move-in", lease: "Lease", property: "Property type", pets: "Pet requirement" };
const fields: { kind: Kind; label: string; placeholder: string; type?: string; hint?: string }[] = [
  { kind: "budget", label: "Monthly budget (SGD)", placeholder: "e.g. 3500", type: "number", hint: "Enter a positive amount." },
  { kind: "bedrooms", label: "Bedrooms", placeholder: "e.g. 2", type: "number", hint: "Enter 0 for a studio." },
  { kind: "area", label: "Location or area", placeholder: "e.g. CBD" },
  { kind: "commute", label: "Commute target and maximum time", placeholder: "e.g. CBD within 30 minutes" },
  { kind: "moveIn", label: "Move-in date", placeholder: "", type: "date" },
  { kind: "lease", label: "Lease duration", placeholder: "e.g. 12 months" },
  { kind: "property", label: "Property type", placeholder: "e.g. Condo" },
  { kind: "pets", label: "Pet requirement", placeholder: "e.g. Cat friendly" },
];

function parseMock(text: string, nextId: number): Constraint[] {
  const found: Omit<Constraint, "id">[] = [];
  const budget = text.match(/(?:预算|budget)[^\d]{0,10}(\d{3,6})/i);
  const bedrooms = text.match(/(\d+)\s*(?:bedrooms?|卧室|房)/i);
  const commute = text.match(/(?:CBD|新加坡\s*CBD)[^，,。]{0,12}?(\d+)\s*分钟/i);
  if (budget) found.push({ kind: "budget", value: `S$${Number(budget[1]).toLocaleString()}/month`, strength: "hard" });
  if (bedrooms) found.push({ kind: "bedrooms", value: `${bedrooms[1]} bedroom${bedrooms[1] === "1" ? "" : "s"}`, strength: "hard" });
  if (/新加坡\s*CBD|\bCBD\b/i.test(text)) found.push({ kind: "area", value: "Singapore CBD", strength: "soft" });
  if (commute) found.push({ kind: "commute", value: `CBD within ${commute[1]} minutes`, strength: "hard" });
  if (/养猫|cat/i.test(text)) found.push({ kind: "pets", value: "Cat friendly", strength: "hard" });
  return found.map((item, index) => ({ ...item, id: nextId + index }));
}

function normalizeValue(kind: Kind, value: string) {
  const trimmed = value.trim();
  if (kind === "budget") return `S$${Number(trimmed).toLocaleString()}/month`;
  if (kind === "bedrooms") return Number(trimmed) === 0 ? "Studio" : `${Number(trimmed)} bedroom${Number(trimmed) === 1 ? "" : "s"}`;
  return trimmed;
}

export function RentalIntake() {
  const [natural, setNatural] = useState("");
  const [constraints, setConstraints] = useState<Constraint[]>([]);
  const [drafts, setDrafts] = useState<Record<Kind, string>>({ budget: "", bedrooms: "", area: "", commute: "", moveIn: "", lease: "", property: "", pets: "" });
  const [errors, setErrors] = useState<Partial<Record<Kind | "intake", string>>>({});
  const [constraintErrors, setConstraintErrors] = useState<Record<number, string>>({});
  const [result, setResult] = useState<ResultState>("editing");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const router = useRouter();
  const nextId = useRef(1);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
  }, []);

  function convertNatural() {
    const parsed = parseMock(natural, nextId.current);
    if (!natural.trim()) return setErrors({ intake: "Enter a rental requirement before converting." });
    if (!parsed.length) return setErrors({ intake: "No supported example terms found. Add a structured constraint below." });
    nextId.current += parsed.length;
    setConstraints(parsed);
    setErrors({});
    setResult("editing");
  }

  function addConstraint(kind: Kind) {
    const value = drafts[kind].trim();
    if (!value || ((kind === "budget" || kind === "bedrooms") && Number(value) < 0) || (kind === "budget" && Number(value) === 0)) {
      setErrors((current) => ({ ...current, [kind]: kind === "budget" ? "Enter a budget greater than 0." : "Enter a valid value." }));
      return;
    }
    setConstraints((current) => [...current, { id: nextId.current++, kind, value: normalizeValue(kind, value), strength: "hard" }]);
    setDrafts((current) => ({ ...current, [kind]: "" }));
    setErrors((current) => ({ ...current, [kind]: undefined, intake: undefined }));
    setResult("editing");
  }

  function updateConstraint(id: number, patch: Partial<Constraint>) {
    setConstraints((current) => current.map((item) => item.id === id ? { ...item, ...patch } : item));
    if (patch.value?.trim()) setConstraintErrors((current) => ({ ...current, [id]: "" }));
    setResult("editing");
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!constraints.length) {
      setErrors((current) => ({ ...current, intake: "Add at least one constraint before continuing." }));
      return;
    }
    const blankIds = constraints.filter(({ value }) => !value.trim()).map(({ id }) => id);
    if (blankIds.length) {
      setConstraintErrors(Object.fromEntries(blankIds.map((id) => [id, "Enter a value or remove this constraint."])));
      return;
    }
    setErrors({});
    setResult("loading");
    setErrorMessage(null);
    const searchConstraints = constraints.map((constraint) => ({
      kind: constraint.kind,
      label: labels[constraint.kind],
      value: constraint.value,
      strength: constraint.strength,
      numericValue: /^(budget|bedrooms)$/.test(constraint.kind)
        ? Number(constraint.value.replace(/[^\d.]/g, ""))
        : undefined,
    }));
    void runSearch(searchConstraints).then((session) => {
      saveSearchSession(session);
      router.push("/rentals/results");
    }).catch((error: unknown) => {
      setResult("error");
      setErrorMessage(error instanceof Error ? error.message : "Search could not continue.");
    });
  }

  function browsePublishedListings() {
    setErrors({});
    setResult("loading");
    setErrorMessage(null);
    void runSearch([]).then((session) => {
      saveSearchSession(session);
      router.push("/rentals/results");
    }).catch((error: unknown) => {
      setResult("error");
      setErrorMessage(error instanceof Error ? error.message : "Published listings could not load.");
    });
  }

  function resetResult() {
    if (timer.current) clearTimeout(timer.current);
    setResult("editing");
  }

  return <div className="space-y-5">
    <PageHeader eyebrow="Rental workspace" title="Tell us what home you need" description="Describe your rental in your own words or build the requirements yourself. Everything on this page stays in this browser session." />
    <Card className="border-primary/20 bg-primary/5">
      <CardContent className="flex flex-col gap-4 p-5 sm:flex-row sm:items-center sm:justify-between">
        <div><p className="font-semibold">Browse all published rentals</p><p className="mt-1 text-sm text-muted-foreground">Open the live inventory first, then filter and compare available listings.</p></div>
        <Button type="button" variant="outline" size="lg" onClick={browsePublishedListings} disabled={result === "loading"}><Search aria-hidden="true" />Browse listings</Button>
      </CardContent>
    </Card>
    <form onSubmit={submit} noValidate className="grid min-w-0 gap-5 xl:grid-cols-[minmax(0,1.15fr)_minmax(20rem,.85fr)]">
      <div className="min-w-0 space-y-5">
        <Card aria-labelledby="describe-title">
          <CardHeader><CardTitle id="describe-title">Start with a description</CardTitle><CardDescription>Mock conversion recognizes the example vocabulary for budget, bedrooms, CBD commute, and cats.</CardDescription></CardHeader>
          <CardContent className="space-y-3">
            <label htmlFor="rental-description" className="block text-sm font-medium">Rental requirement</label>
            <textarea id="rental-description" value={natural} onChange={(event) => { setNatural(event.target.value); setErrors((current) => ({ ...current, intake: undefined })); }} rows={4} placeholder="预算 3500，新加坡 CBD 30 分钟内，2 bedroom，可以养猫" aria-describedby="description-help intake-error" className="w-full resize-y rounded-lg border border-input bg-background px-3 py-2 text-sm shadow-soft placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/25" />
            <p id="description-help" className="text-xs text-muted-foreground">Quick conversion supports budget, bedrooms, CBD commute, and pet requirements. Search results come from the published backend inventory.</p>
            {errors.intake && <p id="intake-error" role="alert" className="text-sm font-medium text-destructive">{errors.intake}</p>}
            <Button type="button" variant="secondary" size="lg" onClick={convertNatural}><Sparkles aria-hidden="true" />Convert example terms</Button>
          </CardContent>
        </Card>

        <Card aria-labelledby="structured-title">
          <CardHeader><CardTitle id="structured-title">Add structured requirements</CardTitle><CardDescription>Add any combination. New requirements start as must-haves and can be changed later.</CardDescription></CardHeader>
          <CardContent className="grid gap-4 sm:grid-cols-2">
            {fields.map((field) => <div key={field.kind} className="flex min-w-0 items-end gap-2">
              <div className="min-w-0 flex-1"><Input id={`field-${field.kind}`} label={field.label} placeholder={field.placeholder} type={field.type} min={field.kind === "budget" ? 1 : field.kind === "bedrooms" ? 0 : undefined} value={drafts[field.kind]} onChange={(event) => setDrafts((current) => ({ ...current, [field.kind]: event.target.value }))} onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); addConstraint(field.kind); } }} hint={field.hint} error={errors[field.kind]} /></div>
              <Button type="button" variant="outline" size="icon-lg" onClick={() => addConstraint(field.kind)} aria-label={`Add ${field.label}`}><Plus aria-hidden="true" /></Button>
            </div>)}
          </CardContent>
        </Card>
      </div>

      <aside className="min-w-0 space-y-5" aria-label="Rental requirement summary">
        <Card aria-labelledby="summary-title">
          <CardHeader className="flex-row items-start justify-between gap-3"><div><CardTitle id="summary-title">Your requirements</CardTitle><CardDescription>{constraints.length} active constraint{constraints.length === 1 ? "" : "s"}</CardDescription></div>{constraints.length > 0 && <Button type="button" variant="ghost" size="sm" onClick={() => { setConstraints([]); resetResult(); }}>Clear all</Button>}</CardHeader>
          <CardContent>
            {constraints.length === 0 ? <div className="rounded-lg border border-dashed p-6 text-center"><Search className="mx-auto mb-2 size-5 text-muted-foreground" aria-hidden="true" /><p className="font-medium">No requirements yet</p><p className="mt-1 text-sm text-muted-foreground">Convert a description or add a field to begin.</p></div> : <ul className="space-y-3">
              {constraints.map((item) => <li key={item.id} className="rounded-lg border bg-background p-3">
                <div className="flex min-w-0 items-start gap-2"><div className="min-w-0 flex-1"><label htmlFor={`constraint-${item.id}`} className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{labels[item.kind]}</label><input id={`constraint-${item.id}`} value={item.value} onChange={(event) => updateConstraint(item.id, { value: event.target.value })} aria-invalid={Boolean(constraintErrors[item.id])} aria-describedby={constraintErrors[item.id] ? `constraint-error-${item.id}` : undefined} className="mt-1 h-9 w-full min-w-0 rounded-md border border-input bg-card px-2 text-sm aria-invalid:border-destructive" />{constraintErrors[item.id] && <p id={`constraint-error-${item.id}`} className="mt-1 text-xs text-destructive">{constraintErrors[item.id]}</p>}</div><Button type="button" variant="ghost" size="icon-sm" onClick={() => { setConstraints((current) => current.filter(({ id }) => id !== item.id)); setConstraintErrors((current) => { const next = { ...current }; delete next[item.id]; return next; }); resetResult(); }} aria-label={`Remove ${labels[item.kind]}`}><X aria-hidden="true" /></Button></div>
                <fieldset className="mt-2 flex gap-2"><legend className="sr-only">Importance for {labels[item.kind]}</legend>{(["hard", "soft"] as const).map((strength) => <label key={strength} className={`cursor-pointer rounded-full border px-2.5 py-1 text-xs font-medium ${item.strength === strength ? "border-primary bg-accent text-accent-foreground" : "text-muted-foreground"}`}><input type="radio" className="sr-only" name={`strength-${item.id}`} checked={item.strength === strength} onChange={() => updateConstraint(item.id, { strength })} />{strength === "hard" ? "Must-have" : "Preference"}</label>)}</fieldset>
              </li>)}
            </ul>}
          </CardContent>
        </Card>

        <Card aria-labelledby="continue-title">
          <CardHeader><CardTitle id="continue-title">Search listings</CardTitle><CardDescription>Uses the configured backend search API and opens evaluated results.</CardDescription></CardHeader>
          <CardContent className="space-y-4">
            <Button type="submit" size="lg" className="w-full" disabled={result === "loading"}>{result === "loading" ? <><LoaderCircle className="animate-spin" aria-hidden="true" />Checking mock requirements…</> : <>Search / Continue<ArrowRight aria-hidden="true" /></>}</Button>
            <div aria-live="polite" aria-atomic="true" className="min-h-24">
              {result === "loading" && <div role="status" className="rounded-lg border bg-muted/40 p-4 text-sm"><p className="font-medium">Searching listings</p><p className="mt-1 text-muted-foreground">Sending supported requirements to the backend…</p></div>}
              {result === "error" && <div role="alert" className="rounded-lg border border-destructive/40 bg-destructive/5 p-4 text-sm"><p className="flex items-center gap-2 font-medium text-destructive"><AlertCircle aria-hidden="true" />Search could not continue</p><p className="mt-1 text-muted-foreground">{errorMessage}</p><Button type="button" variant="outline" size="sm" className="mt-3" onClick={resetResult}>Return to intake</Button></div>}
            </div>
            <div className="border-t pt-4">
              <Link href="/listings/new" className="inline-flex items-center gap-1.5 text-sm font-medium text-primary hover:underline focus-visible:outline-2 focus-visible:outline-offset-2">
                Need to add a property instead? Use conversational intake <ArrowRight aria-hidden="true" className="size-3.5" />
              </Link>
              <p className="mt-1 text-xs text-muted-foreground">The listing is validated and summarized before anything is saved.</p>
            </div>
          </CardContent>
        </Card>
      </aside>
    </form>
  </div>;
}
