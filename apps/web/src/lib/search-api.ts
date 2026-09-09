import type { ConstraintEval, ListingEvaluation, MockListing, RentalConstraint } from "@/lib/listing-types";

const SEARCH_SESSION_KEY = "super-sg-search-session";
const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
const API_TOKEN = process.env.NEXT_PUBLIC_API_TOKEN;

type BackendCriterion = { criterion_id: string; kind: "HARD" | "SOFT"; type: string; target: number | string };
type BackendListing = {
  listing_id: string; observation_id: string; is_active: boolean; is_latest_observation: boolean;
  title: string | null; source_name: string; source_url: string | null; monthly_rent_sgd: number | null;
  bedrooms: number | null; availability_date: string | null;
  field_statuses: Record<string, "PRESENT" | "MISSING" | "AMBIGUOUS" | "INVALID">;
  screening: { overall_hard_outcome: "HARD_PASS" | "HARD_FAIL" | "UNKNOWN" | "NO_HARD_CRITERIA"; decisions: Array<{ criterion_id: string; kind: "HARD" | "SOFT"; type: string; status: "HARD_PASS" | "HARD_FAIL" | "SOFT_MATCH" | "SOFT_MISS" | "UNKNOWN" | "UNSUPPORTED"; explanation: string }> };
};
type BackendSearchResponse = { listings: BackendListing[] };

export type SearchSession = {
  constraints: RentalConstraint[];
  listings: MockListing[];
  evaluations: ListingEvaluation[];
  normalizedListings: BackendListing[];
};

function criterionFor(constraint: RentalConstraint, index: number): BackendCriterion | null {
  const kind = constraint.strength === "hard" ? "HARD" : "SOFT";
  if (constraint.kind === "budget") {
    const target = constraint.numericValue ?? Number(constraint.value.replace(/[^\d.]/g, ""));
    return Number.isFinite(target) ? { criterion_id: `constraint-${index}`, kind, type: "maximum_monthly_rent_sgd", target } : null;
  }
  if (constraint.kind === "bedrooms") {
    const target = constraint.numericValue ?? Number(constraint.value.match(/\d+/)?.[0]);
    return Number.isFinite(target) ? { criterion_id: `constraint-${index}`, kind, type: "minimum_bedroom_count", target } : null;
  }
  if (constraint.kind === "moveIn" && /^\d{4}-\d{2}-\d{2}$/.test(constraint.value)) return { criterion_id: `constraint-${index}`, kind, type: "latest_acceptable_availability_date", target: constraint.value };
  return null;
}

function evaluationFor(listing: BackendListing): ListingEvaluation {
  const constraintEvals: ConstraintEval[] = listing.screening.decisions.map((decision) => ({
    kind: decision.type === "maximum_monthly_rent_sgd" ? "budget" : decision.type === "minimum_bedroom_count" ? "bedrooms" : "moveIn",
    label: decision.criterion_id,
    strength: decision.kind === "HARD" ? "hard" : "soft",
    status: decision.status === "HARD_PASS" || decision.status === "SOFT_MATCH" ? "pass" : decision.status === "HARD_FAIL" || decision.status === "SOFT_MISS" ? "fail" : "missing",
    detail: decision.explanation,
  }));
  const hasMissingFacts = Object.values(listing.field_statuses).some((value) => value !== "PRESENT");
  const status = listing.screening.overall_hard_outcome === "HARD_FAIL"
    ? "rejected"
    : listing.screening.overall_hard_outcome === "UNKNOWN" || hasMissingFacts || constraintEvals.some((item) => item.status === "missing")
      ? "incomplete"
      : "viable";
  return { listingId: listing.listing_id, status, constraintEvals, hasWarnings: Object.values(listing.field_statuses).some((value) => value !== "PRESENT") };
}

function mockListingFor(listing: BackendListing): MockListing {
  const missingFields = Object.entries(listing.field_statuses).filter(([, status]) => status !== "PRESENT").map(([field]) => field);
  return {
    id: listing.listing_id,
    title: listing.title ?? "Untitled listing",
    price: listing.monthly_rent_sgd ?? 0,
    bedrooms: listing.bedrooms ?? 0,
    area: "Backend inventory",
    propertyType: "Apartment",
    commuteMinutes: 0,
    leaseMonths: 0,
    petPolicy: null,
    moveInAvailable: listing.availability_date,
    sources: [listing.source_name],
    duplicateKey: listing.listing_id,
    warnings: missingFields.length ? ["Some normalized listing facts are unavailable."] : [],
    missingFields,
    observationId: listing.observation_id,
    sourceUrl: listing.source_url,
    isActive: listing.is_active,
    isLatestObservation: listing.is_latest_observation,
    fieldStatuses: listing.field_statuses,
    screening: {
      overallHardOutcome: listing.screening.overall_hard_outcome,
      decisions: listing.screening.decisions.map((decision) => ({
        criterionId: decision.criterion_id,
        kind: decision.kind,
        type: decision.type,
        status: decision.status,
        explanation: decision.explanation,
      })),
    },
  };
}

export async function runSearch(constraints: RentalConstraint[]): Promise<SearchSession> {
  if (!API_TOKEN) throw new Error("API token is not configured. Set NEXT_PUBLIC_API_TOKEN for backend search.");
  const mappedCriteria = constraints.map((constraint, index) => ({ constraint, criterion: criterionFor(constraint, index) }));
  const unsupported = mappedCriteria.filter(({ criterion }) => criterion === null).map(({ constraint }) => constraint.label);
  if (unsupported.length) throw new Error(`Unsupported constraints: ${unsupported.join(", ")}. The backend currently supports budget, bedrooms, and move-in constraints only.`);
  const criteria = mappedCriteria.map(({ criterion }) => criterion).filter((criterion): criterion is BackendCriterion => criterion !== null);
  if (constraints.length > 0 && !criteria.length) throw new Error("The backend currently supports budget, bedrooms, and move-in constraints only.");
  const response = await fetch(`${API_BASE_URL}/api/v1/listings/search`, { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${API_TOKEN}` }, body: JSON.stringify({ criteria, limit: 50, rule_set_version: "spec-004-v1" }) });
  if (!response.ok) throw new Error(`Search API failed (${response.status}).`);
  const payload = await response.json() as BackendSearchResponse;
  return {
    constraints,
    listings: payload.listings.map(mockListingFor),
    evaluations: payload.listings.map(evaluationFor),
    normalizedListings: payload.listings,
  };
}

export function saveSearchSession(session: SearchSession) { window.sessionStorage.setItem(SEARCH_SESSION_KEY, JSON.stringify(session)); }
export function loadSearchSession(): SearchSession | null { const value = window.sessionStorage.getItem(SEARCH_SESSION_KEY); return value ? JSON.parse(value) as SearchSession : null; }
