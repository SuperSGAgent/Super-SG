"use client";

import { useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Copy,
  Filter,
  Heart,
  Info,
  Search,
  SlidersHorizontal,
  XCircle,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/state-display";
import { PageHeader } from "@/components/page-header";
import { MOCK_CONSTRAINTS, MOCK_LISTINGS } from "@/lib/mock-listings";
import { evaluateAllListings } from "@/lib/listing-evaluation";
import { groupDuplicates } from "@/lib/listing-dedup";
import { cn } from "@/lib/utils";
import type {
  ConstraintEval,
  DemoState,
  DuplicateGroup,
  ListingEvaluation,
  MockListing,
  ResultsSummary,
  SortMode,
  StatusFilter,
} from "@/lib/listing-types";

const SORT_LABELS: Record<SortMode, string> = {
  recommended: "Recommended",
  "price-asc": "Price: low to high",
  "price-desc": "Price: high to low",
  "commute-asc": "Commute: shortest first",
};

const STATUS_FILTER_LABELS: Record<StatusFilter, string> = {
  all: "All listings",
  viable: "Viable only",
  rejected: "Rejected only",
  incomplete: "Incomplete only",
};

function statusBadgeVariant(status: ListingEvaluation["status"]) {
  if (status === "viable") return "success" as const;
  if (status === "rejected") return "default" as const;
  return "outline" as const;
}

function sortListings(
  listings: MockListing[],
  evaluations: Map<string, ListingEvaluation>,
  mode: SortMode,
): MockListing[] {
  const sorted = [...listings];
  sorted.sort((a, b) => {
    const evalA = evaluations.get(a.id);
    const evalB = evaluations.get(b.id);
    const statusOrder = { viable: 0, incomplete: 1, rejected: 2 };
    if (mode === "recommended") {
      const statusDiff = (evalA?.status ? statusOrder[evalA.status] : 2) - (evalB?.status ? statusOrder[evalB.status] : 2);
      if (statusDiff !== 0) return statusDiff;
      const priceDiff = a.price - b.price;
      if (priceDiff !== 0) return priceDiff;
      return a.id.localeCompare(b.id);
    }
    if (mode === "price-asc") {
      const diff = a.price - b.price;
      return diff !== 0 ? diff : a.id.localeCompare(b.id);
    }
    if (mode === "price-desc") {
      const diff = b.price - a.price;
      return diff !== 0 ? diff : a.id.localeCompare(b.id);
    }
    if (mode === "commute-asc") {
      const diff = a.commuteMinutes - b.commuteMinutes;
      return diff !== 0 ? diff : a.id.localeCompare(b.id);
    }
    return 0;
  });
  return sorted;
}

function ConstraintEvalRow({ eval: e }: { eval: ConstraintEval }) {
  const icon = e.status === "pass" ? CheckCircle2 : e.status === "fail" ? XCircle : Info;
  const colorClass = e.status === "pass" ? "text-emerald-600" : e.status === "fail" ? "text-destructive" : "text-amber-600";
  const Icon = icon;
  return (
    <div className="flex items-start gap-2 text-sm">
      <Icon aria-hidden="true" className={cn("mt-0.5 size-4 shrink-0", colorClass)} />
      <div className="min-w-0">
        <span className="font-medium">{e.label}</span>
        <span className="text-muted-foreground"> — {e.detail}</span>
        {e.strength === "soft" && <Badge variant="outline" className="ml-2 text-[10px]">Preference</Badge>}
      </div>
    </div>
  );
}

function ListingCard({
  listing,
  evaluation,
  duplicateGroup,
  isShortlisted,
  onToggleShortlist,
}: {
  listing: MockListing;
  evaluation: ListingEvaluation;
  duplicateGroup?: DuplicateGroup;
  isShortlisted: boolean;
  onToggleShortlist: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const bedroomLabel = listing.bedrooms === 0 ? "Studio" : `${listing.bedrooms} BR`;

  return (
    <Card
      aria-labelledby={`listing-title-${listing.id}`}
      className={cn(
        "transition-shadow",
        evaluation.status === "rejected" && "border-destructive/20",
        isShortlisted && "ring-2 ring-primary/30",
      )}
    >
      <CardHeader className="space-y-3">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <CardTitle id={`listing-title-${listing.id}`} className="text-base">{listing.title}</CardTitle>
              <Badge variant={statusBadgeVariant(evaluation.status)}>
                {evaluation.status === "viable" ? "Viable" : evaluation.status === "rejected" ? "Rejected" : "Incomplete"}
              </Badge>
              {duplicateGroup && duplicateGroup.listingIds.length > 1 && (
                <Badge variant="outline" title={`Grouped from ${duplicateGroup.sources.length} sources`}>
                  <Copy aria-hidden="true" className="mr-1 size-3" />
                  {duplicateGroup.sources.length} sources
                </Badge>
              )}
            </div>
            <CardDescription className="mt-1">
              <span className="font-medium text-foreground">S${listing.price.toLocaleString()}/mo</span>
              <span className="mx-2" aria-hidden="true">·</span>
              {bedroomLabel}
              <span className="mx-2" aria-hidden="true">·</span>
              {listing.area}
              <span className="mx-2" aria-hidden="true">·</span>
              {listing.propertyType}
            </CardDescription>
          </div>
          <Button
            variant={isShortlisted ? "destructive" : "outline"}
            size="icon-sm"
            onClick={onToggleShortlist}
            aria-label={isShortlisted ? `Remove ${listing.title} from shortlist` : `Shortlist ${listing.title}`}
            aria-pressed={isShortlisted}
          >
            <Heart aria-hidden="true" className={cn("size-4", isShortlisted && "fill-current")} />
          </Button>
        </div>

        <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
          <span>Commute: {listing.commuteMinutes} min</span>
          <span>Lease: {listing.leaseMonths} mo</span>
          <span>Pets: {listing.petPolicy === null ? "Unknown" : listing.petPolicy === "any" ? "Any" : listing.petPolicy === "cats" ? "Cats" : listing.petPolicy === "dogs" ? "Dogs" : "None"}</span>
        </div>

        {duplicateGroup && duplicateGroup.listingIds.length > 1 && (
          <p className="text-xs text-muted-foreground">
            Duplicate listing found across: {duplicateGroup.sources.join(", ")}
          </p>
        )}

        {listing.warnings.length > 0 && (
          <div role="note" className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">
            <AlertTriangle aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
            <div>
              <p className="font-medium">Mock warnings</p>
              {listing.warnings.map((w, i) => <p key={i}>{w}</p>)}
            </div>
          </div>
        )}

        {listing.missingFields.length > 0 && (
          <div className="flex items-start gap-2 rounded-lg border border-dashed p-3 text-xs text-muted-foreground">
            <Info aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
            <div>
              <p className="font-medium">Missing information</p>
              <p>{listing.missingFields.map((f) => f === "petPolicy" ? "Pet policy" : f === "moveInAvailable" ? "Move-in date" : f).join(", ")} not provided.</p>
            </div>
          </div>
        )}
      </CardHeader>

      <CardContent className="space-y-3">
        <Button
          variant="ghost"
          size="sm"
          onClick={() => setExpanded(!expanded)}
          aria-expanded={expanded}
          aria-controls={`eval-details-${listing.id}`}
          className="gap-1.5"
        >
          {expanded ? <ChevronUp aria-hidden="true" className="size-4" /> : <ChevronDown aria-hidden="true" className="size-4" />}
          {expanded ? "Hide" : "Show"} constraint details
        </Button>

        {expanded && (
          <div id={`eval-details-${listing.id}`} className="space-y-2 rounded-lg border bg-muted/30 p-3">
            {evaluation.constraintEvals.map((e) => (
              <ConstraintEvalRow key={e.kind} eval={e} />
            ))}
          </div>
        )}

        <p className="text-[11px] leading-4 text-muted-foreground">
          Mock data — not verified for availability or accuracy.
        </p>
      </CardContent>
    </Card>
  );
}

export function ListingResults() {
  const [demoState, setDemoState] = useState<DemoState>("populated");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [sortMode, setSortMode] = useState<SortMode>("recommended");
  const [shortlist, setShortlist] = useState<Set<string>>(new Set());

  const allEvaluations = useMemo(
    () => evaluateAllListings(MOCK_LISTINGS, MOCK_CONSTRAINTS),
    [],
  );

  const duplicateGroups = useMemo(() => groupDuplicates(MOCK_LISTINGS), []);

  const duplicateGroupMap = useMemo(() => {
    const map = new Map<string, DuplicateGroup>();
    for (const group of duplicateGroups) {
      for (const id of group.listingIds) {
        map.set(id, group);
      }
    }
    return map;
  }, [duplicateGroups]);

  const representativeIds = useMemo(() => {
    const ids = new Set<string>();
    for (const group of duplicateGroups) {
      ids.add(group.listingIds[0]);
    }
    return ids;
  }, [duplicateGroups]);

  const deduplicatedListings = useMemo(
    () => MOCK_LISTINGS.filter((l) => representativeIds.has(l.id)),
    [representativeIds],
  );

  const summary: ResultsSummary = useMemo(() => {
    let viable = 0, rejected = 0, incomplete = 0;
    for (const listing of deduplicatedListings) {
      const ev = allEvaluations.get(listing.id);
      if (ev?.status === "viable") viable++;
      else if (ev?.status === "rejected") rejected++;
      else if (ev?.status === "incomplete") incomplete++;
    }
    return {
      total: deduplicatedListings.length,
      viable,
      rejected,
      incomplete,
      shortlisted: shortlist.size,
    };
  }, [deduplicatedListings, allEvaluations, shortlist]);

  const filteredListings = useMemo(() => {
    let listings = deduplicatedListings;
    if (statusFilter !== "all") {
      listings = listings.filter((l) => allEvaluations.get(l.id)?.status === statusFilter);
    }
    return sortListings(listings, allEvaluations, sortMode);
  }, [deduplicatedListings, allEvaluations, statusFilter, sortMode]);

  function toggleShortlist(id: string) {
    setShortlist((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  if (demoState === "loading") {
    return (
      <>
        <PageHeader eyebrow="Listing intelligence" title="Mock search results" description="Deterministic evaluation of mock rental listings against your requirements." />
        <LoadingState label="Evaluating mock listings" />
        <div className="mt-4 flex justify-center">
          <Button variant="outline" size="sm" onClick={() => setDemoState("populated")}>Back to results</Button>
        </div>
      </>
    );
  }

  if (demoState === "error") {
    return (
      <>
        <PageHeader eyebrow="Listing intelligence" title="Mock search results" description="Deterministic evaluation of mock rental listings against your requirements." />
        <ErrorState title="Mock search could not load" description="This is the selected demo error state. No network request was made." actionLabel="Return to results" onAction={() => setDemoState("populated")} />
      </>
    );
  }

  if (demoState === "empty") {
    return (
      <>
        <PageHeader eyebrow="Listing intelligence" title="Mock search results" description="Deterministic evaluation of mock rental listings against your requirements." />
        <EmptyState icon={Search} title="No mock results" description="This demo state shows an empty result set. Adjust your requirements to see mock listings." />
        <div className="mt-4 flex justify-center">
          <Button variant="outline" size="sm" onClick={() => setDemoState("populated")}>View populated results</Button>
        </div>
      </>
    );
  }

  return (
    <>
      <PageHeader
        eyebrow="Listing intelligence"
        title="Mock search results"
        description="Deterministic evaluation of mock rental listings against your requirements. All data is local and not verified."
      />

      <div className="mb-6 flex flex-wrap items-center gap-3">
        <label htmlFor="demo-state-select" className="text-sm font-medium">Demo state</label>
        <select
          id="demo-state-select"
          value={demoState}
          onChange={(e) => setDemoState(e.target.value as DemoState)}
          className="h-8 rounded-lg border border-input bg-background px-3 text-sm"
        >
          <option value="populated">Populated results</option>
          <option value="loading">Loading</option>
          <option value="empty">Empty</option>
          <option value="error">Error</option>
          <option value="no-viable">No viable</option>
        </select>
      </div>

      {demoState === "no-viable" && (
        <Card className="mb-6 border-destructive/20">
          <CardContent className="flex items-start gap-3 p-5">
            <XCircle aria-hidden="true" className="mt-0.5 size-5 shrink-0 text-destructive" />
            <div>
              <p className="font-medium">No viable listings found</p>
              <p className="mt-1 text-sm text-muted-foreground">All mock listings were rejected or incomplete with the current requirements.</p>
              <div className="mt-3 space-y-1 text-sm">
                <p><strong>Rejected:</strong> {summary.rejected} listing{summary.rejected === 1 ? "" : "s"} failed hard constraints.</p>
                <p><strong>Incomplete:</strong> {summary.incomplete} listing{summary.incomplete === 1 ? "" : "s"} have missing information.</p>
              </div>
              <Button variant="outline" size="sm" className="mt-3" onClick={() => setDemoState("populated")}>
                Adjust requirements <ArrowRight aria-hidden="true" className="ml-1.5 size-3.5" />
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {demoState === "populated" && (
        <>
          <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-5" role="region" aria-label="Results summary">
            <Card className="p-3 text-center">
              <p className="text-2xl font-semibold">{summary.total}</p>
              <p className="text-xs text-muted-foreground">Total</p>
            </Card>
            <Card className="border-emerald-200 p-3 text-center">
              <p className="text-2xl font-semibold text-emerald-600">{summary.viable}</p>
              <p className="text-xs text-muted-foreground">Viable</p>
            </Card>
            <Card className="border-destructive/20 p-3 text-center">
              <p className="text-2xl font-semibold text-destructive">{summary.rejected}</p>
              <p className="text-xs text-muted-foreground">Rejected</p>
            </Card>
            <Card className="border-amber-200 p-3 text-center">
              <p className="text-2xl font-semibold text-amber-600">{summary.incomplete}</p>
              <p className="text-xs text-muted-foreground">Incomplete</p>
            </Card>
            <Card className="p-3 text-center">
              <p className="text-2xl font-semibold">{summary.shortlisted}</p>
              <p className="text-xs text-muted-foreground">Shortlisted</p>
            </Card>
          </div>

          <Card className="mb-6" aria-labelledby="requirements-summary-title">
            <CardHeader>
              <CardTitle id="requirements-summary-title" className="text-sm">Your requirements</CardTitle>
            </CardHeader>
            <CardContent>
              <div className="flex flex-wrap gap-2">
                {MOCK_CONSTRAINTS.map((c) => (
                  <Badge key={c.kind} variant={c.strength === "hard" ? "default" : "outline"}>
                    {c.label}: {c.value}
                    {c.strength === "soft" && " (preference)"}
                  </Badge>
                ))}
              </div>
            </CardContent>
          </Card>

          <div className="mb-4 flex flex-wrap items-center gap-3" role="search" aria-label="Filter and sort results">
            <div className="flex items-center gap-2">
              <Filter aria-hidden="true" className="size-4 text-muted-foreground" />
              <label htmlFor="status-filter" className="sr-only">Filter by status</label>
              <select
                id="status-filter"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value as StatusFilter)}
                className="h-8 rounded-lg border border-input bg-background px-3 text-sm"
              >
                {Object.entries(STATUS_FILTER_LABELS).map(([value, label]) => (
                  <option key={value} value={value}>{label}</option>
                ))}
              </select>
            </div>
            <div className="flex items-center gap-2">
              <SlidersHorizontal aria-hidden="true" className="size-4 text-muted-foreground" />
              <label htmlFor="sort-mode" className="sr-only">Sort order</label>
              <select
                id="sort-mode"
                value={sortMode}
                onChange={(e) => setSortMode(e.target.value as SortMode)}
                className="h-8 rounded-lg border border-input bg-background px-3 text-sm"
              >
                {Object.entries(SORT_LABELS).map(([value, label]) => (
                  <option key={value} value={value}>{label}</option>
                ))}
              </select>
            </div>
            <span className="text-xs text-muted-foreground">
              Showing {filteredListings.length} of {summary.total}
            </span>
          </div>

          {filteredListings.length === 0 ? (
            <EmptyState icon={Filter} title="No matching listings" description="No listings match the current filter. Try a different filter." />
          ) : (
            <div className="page-grid">
              {filteredListings.map((listing) => {
                const evaluation = allEvaluations.get(listing.id);
                if (!evaluation) return null;
                const group = duplicateGroupMap.get(listing.id);
                return (
                  <ListingCard
                    key={listing.id}
                    listing={listing}
                    evaluation={evaluation}
                    duplicateGroup={group && group.listingIds.length > 1 ? group : undefined}
                    isShortlisted={shortlist.has(listing.id)}
                    onToggleShortlist={() => toggleShortlist(listing.id)}
                  />
                );
              })}
            </div>
          )}

          <p className="mt-6 text-center text-xs text-muted-foreground">
            All listings shown are mock data for demonstration purposes. No real availability, pricing, or CEA verification is implied.
          </p>
        </>
      )}
    </>
  );
}
