"use client";

import { SelectionAdvicePanel } from "@/components/selection-advice";

import { rentalValueLabel } from "@/lib/search-api";
import { ProtectedMedia } from "@/components/protected-media";
import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { useRouter } from "next/navigation";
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
import { CommuteEvidencePanel } from "@/components/commute-evidence-panel";
import type { CommuteRoute } from "@/lib/commute-api";
import { MOCK_CONSTRAINTS } from "@/lib/mock-listings";
import { evaluateAllListings } from "@/lib/listing-evaluation";
import { groupDuplicates } from "@/lib/listing-dedup";
import { deriveNoViableListings, filterListings, sortListings, summarizeListings } from "@/lib/listing-results";
import { cn } from "@/lib/utils";
import type {
  ConstraintEval,
  DemoState,
  DuplicateGroup,
  ListingEvaluation,
  MockListing,
  SortMode,
  StatusFilter,
} from "@/lib/listing-types";
import { isHistoricalSearchSession } from "@/lib/search-api";
import type { SearchSession } from "@/lib/search-api";
import { addToShortlist, listShortlist, removeFromShortlist } from "@/lib/shortlist-api";
import { useAuth } from "@/components/auth-provider";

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
  isShortlistPending,
  onToggleShortlist,
  commuteRoute,
  historical = false,
  firstChoice = false,
}: {
  listing: MockListing;
  evaluation: ListingEvaluation;
  duplicateGroup?: DuplicateGroup;
  isShortlisted: boolean;
  isShortlistPending: boolean;
  onToggleShortlist: () => void;
  commuteRoute?: CommuteRoute;
  historical?: boolean;
  firstChoice?: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const bedroomLabel = listing.advisorGroup && listing.fieldStatuses?.bedrooms !== "PRESENT" ? "卧室数待核实" : listing.bedrooms === 0 ? "Studio" : `${listing.bedrooms} BR`;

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
        {listing.media?.length ? <div><div className="grid grid-cols-3 gap-2">{listing.media.slice(0, 3).map((item, index) => <ProtectedMedia key={`${item.mediaId}-${index}`} id={item.mediaId} type={item.type} alt={`${listing.title} ${index + 1}`} className="aspect-video w-full rounded-lg object-cover" />)}</div>{listing.media.some((item) => item.scope === "development") && <p className="mt-1 text-[11px] text-muted-foreground">部分图片为项目/建筑参考图，并非该出租单元室内实拍；请打开来源核对。</p>}{listing.media.find((item) => item.sourceUrl)?.sourceUrl && <a className="mt-1 inline-block text-[11px] text-primary underline" href={listing.media.find((item) => item.sourceUrl)?.sourceUrl ?? "#"} target="_blank" rel="noreferrer">查看媒体来源</a>}</div> : null}
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <CardTitle id={`listing-title-${listing.id}`} className="text-base">{listing.title}</CardTitle>
              {!historical && firstChoice && <Badge variant="outline">建议优先核对 · 由你决定</Badge>}
              <Badge variant={historical ? "outline" : statusBadgeVariant(evaluation.status)}>
                {historical ? "历史推荐 · 请重新匹配" : listing.advisorGroup === "alternative" ? "有取舍的备选" : listing.advisorGroup === "pending" ? "初步候选 · 待核实" : listing.advisorGroup === "primary" ? "主要推荐" : evaluation.status === "viable" ? "Viable" : evaluation.status === "rejected" ? "Rejected" : "Incomplete"}
              </Badge>
              {!historical && listing.recommendationScore != null && evaluation.status !== "rejected" && <Badge variant="outline">Match {listing.recommendationScore}/100</Badge>}
              {duplicateGroup && duplicateGroup.listingIds.length > 1 && (
                <Badge variant="outline" title={`Grouped from ${duplicateGroup.sources.length} sources`}>
                  <Copy aria-hidden="true" className="mr-1 size-3" />
                  {duplicateGroup.sources.length} sources
                </Badge>
              )}
            </div>
            <CardDescription className="mt-1">
              <span className="font-medium text-foreground">{listing.rentVerified === false ? "月租待核实" : `S$${listing.price.toLocaleString()}/mo`}</span>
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
            disabled={isShortlistPending}
            aria-label={isShortlisted ? `Remove ${listing.title} from shortlist` : `Shortlist ${listing.title}`}
            aria-pressed={isShortlisted}
          >
            <Heart aria-hidden="true" className={cn("size-4", isShortlisted && "fill-current")} />
          </Button>
        </div>

        {!listing.advisorGroup && <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
          <span>Commute: {commuteRoute?.total_minutes != null ? `${commuteRoute.total_minutes} min verified` : listing.commuteMinutes == null ? "Not verified" : `${listing.commuteMinutes} min`}</span>
          <span>Lease: {listing.leaseMonths > 0 ? `${listing.leaseMonths} mo` : "Not verified"}</span>
          <span>Pets: {listing.petPolicy === null ? "Unknown" : listing.petPolicy === "any" ? "Any" : listing.petPolicy === "cats" ? "Cats" : listing.petPolicy === "dogs" ? "Dogs" : "None"}</span>
        </div>}
        {listing.recommendationReasons?.length ? <ul className="space-y-1 text-xs text-muted-foreground">{listing.recommendationReasons.map((reason) => <li key={reason}>• {reason}</li>)}</ul> : null}

        {duplicateGroup && duplicateGroup.listingIds.length > 1 && (
          <p className="text-xs text-muted-foreground">
            Duplicate listing found across: {duplicateGroup.sources.join(", ")}
          </p>
        )}

        {listing.warnings.length > 0 && (
          <div role="note" className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">
            <AlertTriangle aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
            <div>
              <p className="font-medium">{listing.isActive === false ? "Listing warning" : "Data warnings"}</p>
              {listing.warnings.map((w, i) => <p key={i}>{w}</p>)}
            </div>
          </div>
        )}

        {!listing.advisorGroup && listing.missingFields.length > 0 && (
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
              <ConstraintEvalRow key={e.label} eval={e} />
            ))}
            {commuteRoute && <div className="mt-3 border-t pt-3 text-xs text-muted-foreground">
              <p className="font-medium text-foreground">Route evidence · {commuteRoute.provider} {commuteRoute.provider_version}</p>
              <p>{commuteRoute.total_minutes} min total · {Math.round((commuteRoute.walking_seconds ?? 0) / 60)} min walking · {commuteRoute.transfers ?? 0} transfer(s)</p>
              <ol className="mt-2 space-y-1">{commuteRoute.legs.map((leg) => <li key={`${leg.sequence}-${leg.mode}`}>{leg.sequence}. {leg.mode}{leg.route_name ? ` ${leg.route_name}` : ""} · {Math.round(leg.duration_seconds / 60)} min{leg.from_name && leg.to_name ? ` · ${leg.from_name} → ${leg.to_name}` : ""}</li>)}</ol>
              <p className="mt-2">Queried {new Date(commuteRoute.queried_at).toLocaleString()} · expires {new Date(commuteRoute.expires_at).toLocaleString()}</p>
            </div>}
          </div>
        )}

        <p className="text-[11px] leading-4 text-muted-foreground">
          {listing.isActive === false ? "This listing is not active in the backend inventory." : listing.isLatestObservation === false ? "This result is not the latest observation." : "Availability and pricing are subject to source verification."}
        </p>
      </CardContent>
    </Card>
  );
}

export function ListingResults() {
  const auth = useAuth();
  const router = useRouter();
  const [demoState, setDemoState] = useState<DemoState>("populated");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [sortMode, setSortMode] = useState<SortMode>("recommended");
  const [shortlist, setShortlist] = useState<Set<string>>(new Set());
  const [shortlistPending, setShortlistPending] = useState<Set<string>>(new Set());
  const [shortlistError, setShortlistError] = useState<string | null>(null);
  const [commuteRoutes, setCommuteRoutes] = useState<Map<string, CommuteRoute>>(new Map());
  const receiveCommuteRoutes = useCallback((routes: CommuteRoute[]) => {
    setCommuteRoutes(new Map(routes.map((route) => [route.listing_id, route])));
  }, []);
  const serializedSearchSession = useSyncExternalStore(
    () => () => undefined,
    () => window.sessionStorage.getItem("super-sg-search-session") ?? "",
    () => "",
  );
  const sessionLoaded = useSyncExternalStore(
    () => () => undefined,
    () => true,
    () => false,
  );
  const searchSession = useMemo(
    () => serializedSearchSession ? JSON.parse(serializedSearchSession) as SearchSession : null,
    [serializedSearchSession],
  );
  const isApiBacked = searchSession !== null;

  useEffect(() => {
    if (!isApiBacked || auth.loading || auth.isGuest) return;
    let active = true;
    listShortlist()
      .then((items) => { if (active) setShortlist(new Set(items.map((item) => item.listingId))); })
      .catch((cause: unknown) => { if (active) setShortlistError(cause instanceof Error ? cause.message : "Saved state could not be loaded."); });
    return () => { active = false; };
  }, [auth.isGuest, auth.loading, isApiBacked]);

  const sourceListings = useMemo(() => searchSession ? searchSession.listings : [], [searchSession]);
  const historical = isHistoricalSearchSession(searchSession);
  const sourceConstraints = searchSession?.constraints ?? MOCK_CONSTRAINTS;

  const allEvaluations = useMemo(
    () => searchSession
      ? new Map(searchSession.evaluations.map((evaluation) => [evaluation.listingId, evaluation]))
      : evaluateAllListings(sourceListings, sourceConstraints),
    [searchSession, sourceConstraints, sourceListings],
  );

  const duplicateGroups = useMemo(() => groupDuplicates(sourceListings), [sourceListings]);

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
    () => sourceListings.filter((l) => representativeIds.has(l.id)),
    [representativeIds, sourceListings],
  );

  const noViableListings = useMemo(
    () => deriveNoViableListings(deduplicatedListings, allEvaluations),
    [deduplicatedListings, allEvaluations],
  );

  const noViable = deduplicatedListings.length > 0 && summaryFor(deduplicatedListings, allEvaluations).viable === 0;
  const stateListings = !isApiBacked && demoState === "no-viable" ? noViableListings : deduplicatedListings;

  const summary = useMemo(
    () => summarizeListings(stateListings, allEvaluations, shortlist),
    [stateListings, allEvaluations, shortlist],
  );

  function summaryFor(listings: readonly MockListing[], evaluations: ReadonlyMap<string, ListingEvaluation>) {
    let viable = 0;
    for (const listing of listings) if (evaluations.get(listing.id)?.status === "viable") viable += 1;
    return { viable };
  }

  const filteredListings = useMemo(() => {
    const listings = filterListings(stateListings, allEvaluations, statusFilter, "all");
    return searchSession?.recommendation?.advisor && sortMode === "recommended" ? listings : sortListings(listings, allEvaluations, sortMode);
  }, [stateListings, allEvaluations, statusFilter, sortMode, searchSession]);

  async function toggleShortlist(id: string) {
    if (auth.isGuest) {
      setShortlistError("Sign in to save listings and restore them on another device.");
      return;
    }
    if (shortlistPending.has(id)) return;
    const wasSaved = shortlist.has(id);
    setShortlistError(null);
    setShortlistPending((current) => new Set(current).add(id));
    try {
      if (wasSaved) await removeFromShortlist(id);
      else await addToShortlist(id);
      setShortlist((current) => {
        const next = new Set(current);
        if (wasSaved) next.delete(id); else next.add(id);
        return next;
      });
    } catch (cause) {
      setShortlistError(cause instanceof Error ? cause.message : "Saved state could not be updated.");
    } finally {
      setShortlistPending((current) => { const next = new Set(current); next.delete(id); return next; });
    }
  }

  if (!sessionLoaded) {
    return <LoadingState label="Loading search results" />;
  }

  if (!isApiBacked && demoState === "loading") {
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

  if (!isApiBacked && demoState === "error") {
    return (
      <>
        <PageHeader eyebrow="Listing intelligence" title="Mock search results" description="Deterministic evaluation of mock rental listings against your requirements." />
        <ErrorState title="Mock search could not load" description="This is the selected demo error state. No network request was made." actionLabel="Return to results" onAction={() => setDemoState("populated")} />
      </>
    );
  }

  if (!isApiBacked && demoState === "empty") {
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
        title={isApiBacked ? "Search results" : "Mock search results"}
        description={isApiBacked ? "Compare current inventory against your confirmed needs, with verified facts, trade-offs and unknowns kept separate." : "Deterministic evaluation of mock rental listings against your requirements. Direct access is a development fallback."}
      />

      {shortlistError && <div role="alert" className="mb-4 rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">{shortlistError}</div>}
      {!historical && <SelectionAdvicePanel advice={searchSession?.recommendation?.selection_advice} />}

      {historical && <Card className="mb-6 border-amber-200" role="status"><CardContent className="space-y-3 p-4"><p>历史推荐 · 请重新匹配。以下结果保留了旧版本依据，不能视为当前确认匹配。</p><Button variant="outline" onClick={() => router.push("/rentals")}>回到租房顾问重新匹配</Button></CardContent></Card>}
      {!historical && searchSession?.recommendation && <Card className="mb-6" aria-labelledby="recommendation-snapshot-title"><CardHeader><CardTitle id="recommendation-snapshot-title">房源比较与建议</CardTitle><CardDescription>{searchSession.recommendation.summary_text}</CardDescription></CardHeader><CardContent className="space-y-3">{searchSession.recommendation.advisor ? <p className="text-sm">主要推荐 {searchSession.recommendation.confirmed_matches.length} · 备选 {searchSession.recommendation.alternatives?.length ?? 0} · 待核实 {searchSession.recommendation.needs_confirmation.length} · 初步浏览 {searchSession.recommendation.preview?.length ?? 0}</p> : <div className="grid gap-3 sm:grid-cols-2"><div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3"><p className="font-medium text-emerald-800">Confirmed matches</p><p className="text-sm text-emerald-700">{searchSession.recommendation.confirmed_matches.length} candidates satisfy the currently verified hard conditions.</p></div><div className="rounded-lg border border-amber-200 bg-amber-50 p-3"><p className="font-medium text-amber-800">Needs confirmation</p><p className="text-sm text-amber-700">{searchSession.recommendation.needs_confirmation.length} candidates lack evidence for at least one hard condition.</p></div></div>}{searchSession.recommendation.high_impact_disclosures.map((item) => <p key={item} className="flex items-start gap-2 text-sm text-muted-foreground"><AlertTriangle className="mt-0.5 size-4 shrink-0 text-amber-600" />{item}</p>)}</CardContent></Card>}

      {!isApiBacked && <div className="mb-6 flex flex-wrap items-center gap-3">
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
      </div>}

      {((!isApiBacked && demoState === "no-viable") || (isApiBacked && noViable)) && (
        <Card className="mb-6 border-destructive/20">
          <CardContent className="flex items-start gap-3 p-5">
            <XCircle aria-hidden="true" className="mt-0.5 size-5 shrink-0 text-destructive" />
            <div>
              <p className="font-medium" role="status" aria-live="polite">No viable listings found</p>
              <p className="mt-1 text-sm text-muted-foreground">All returned listings were rejected or incomplete with the current requirements.</p>
              <div className="mt-3 space-y-1 text-sm">
                <p><strong>Rejected:</strong> {summary.rejected} listing{summary.rejected === 1 ? "" : "s"} failed hard constraints.</p>
                <p><strong>Incomplete:</strong> {summary.incomplete} listing{summary.incomplete === 1 ? "" : "s"} have missing information.</p>
              </div>
              <Button variant="outline" size="sm" className="mt-3" onClick={() => isApiBacked ? router.push("/rentals") : setDemoState("populated")}>
                Adjust requirements <ArrowRight aria-hidden="true" className="ml-1.5 size-3.5" />
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {(isApiBacked || demoState === "populated" || demoState === "no-viable") && (
        <>
          {!historical && !searchSession?.recommendation?.advisor && searchSession?.taskId && <CommuteEvidencePanel
            session={searchSession}
            listingIds={deduplicatedListings.map((listing) => listing.id)}
            onRoutes={receiveCommuteRoutes}
          />}
          {!historical && <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-5" role="region" aria-label="Results summary">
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
          </div>}

          <Card className="mb-6" aria-labelledby="requirements-summary-title">
            <CardHeader>
              <CardTitle id="requirements-summary-title" className="text-sm">Your requirements</CardTitle>
            </CardHeader>
            <CardContent>
              <div className="flex flex-wrap gap-2">
                {sourceConstraints.map((c) => (
                  <Badge key={c.kind} variant={c.strength === "hard" ? "default" : "outline"}>
                    {c.label}: {rentalValueLabel(c.value)}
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
                historical={historical}
                    firstChoice={searchSession?.recommendation?.selection_advice?.status === "recommended" && searchSession.recommendation.selection_advice.first_choice_id === listing.id && listing.advisorGroup === "primary"}
                    key={listing.id}
                    listing={listing}
                    evaluation={evaluation}
                    duplicateGroup={group && group.listingIds.length > 1 ? group : undefined}
                    isShortlisted={shortlist.has(listing.id)}
                    isShortlistPending={shortlistPending.has(listing.id)}
                    onToggleShortlist={() => void toggleShortlist(listing.id)}
                    commuteRoute={commuteRoutes.get(listing.id)}
                  />
                );
              })}
            </div>
          )}

          <p className="mt-6 text-center text-xs text-muted-foreground">
            {isApiBacked ? "Results are sourced from the configured backend listing inventory; availability and CEA verification are not implied." : "Direct-access results are a development-only mock fallback."}
          </p>
        </>
      )}
    </>
  );
}
