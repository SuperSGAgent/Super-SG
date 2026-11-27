import { chatFailure } from "./chat-errors";
import type { RentalExtractionStatus } from "@/lib/rental-feedback";
import { withoutMediaUrls } from "@/lib/media-api";
import type { ConstraintEval, ListingEvaluation, MockListing, RentalConstraint } from "@/lib/listing-types";
import { authorizedUserFetch } from "@/lib/auth-client";

const SEARCH_SESSION_KEY = "super-sg-search-session";

type BackendCriterion = { criterion_id: string; kind: "HARD" | "SOFT"; type: string; target: number | string | string[] };
export type BackendListing = {
  listing_id: string; observation_id: string; is_active: boolean; is_latest_observation: boolean;
  title: string | null; description: string | null; source_name: string; source_url: string | null; address: string | null; property_type: string | null; monthly_rent_sgd: number | null;
  bedrooms: number | null; availability_date: string | null; availability_text: string | null; max_occupants: number | null;
  bathrooms: number | null; floor_area_sqft: number | null; furnished_status: string | null;
  media: Array<{ media_type: "image" | "video"; media_id?: string; url: string | null; media_scope: "unit" | "development"; source_url: string | null }>;
  field_statuses: Record<string, "PRESENT" | "MISSING" | "AMBIGUOUS" | "INVALID">;
  screening: { comparison_scope?: "source_filter" | "current_party" | "legacy_unqualified"; overall_hard_outcome: "HARD_PASS" | "HARD_FAIL" | "UNKNOWN" | "NO_HARD_CRITERIA"; decisions: Array<{ criterion_id: string; kind: "HARD" | "SOFT"; type: string; status: "HARD_PASS" | "HARD_FAIL" | "SOFT_MATCH" | "SOFT_MISS" | "UNKNOWN" | "UNSUPPORTED"; explanation: string }> };
  eligibility: "eligible" | "needs_confirmation";
  deterministic_score: number;
  score_version: string;
  advisor_group?: "primary" | "alternative" | "pending" | null;
  advisor_evidence?: { monthly_status: "verified" | "unknown" | "conflict" } | null;
  match_reasons: Array<{ code: string; field: string | null; explanation: string }>;
  missing_fields: string[];
};
export type BackendSearchResponse = { rule_set_version?: string; total?: number; listings: BackendListing[]; next_cursor?: string | null; unavailable_dimensions?: string[] };

export type RecommendationCandidate = {
  listing: BackendListing;
  category: "confirmed_match" | "needs_confirmation";
  satisfied: string[];
  tradeoffs: string[];
  unknowns: string[];
  route_evidence_id: string | null;
  route_queried_at: string | null;
  why_suitable?: string | null;
  next_verification?: string | null;
};

export type RecommendationExperience = {
  selection_advice?: {
    policy_version: "renter-selection-v1";
    status: "recommended" | "withheld";
    first_choice_id: string | null;
    alternative_ids: string[];
    reason_code: string;
    scope: "current_retrieved_pool";
    summary: string;
  } | null;
  status: "results" | "no_results" | "ambiguous";
  binding: { feedback_revision?: number; snapshot_id: string; task_id: string; workflow_run_id: string; preference_revision: number; catalog_revision: string; rule_set_version: string; score_version: string; observation_ids: string[]; generated_at: string; ranking_policy_version?: string | null; assessment_policy_version?: string | null; assessment_context_identity?: string | null; candidate_assessment_revisions?: Record<string, string>; context_current?: boolean | null; route_context_id?: string | null; route_policy_version?: string | null; route_evidence_revisions?: Record<string, string>; expires_at?: string | null };
  search_result: BackendSearchResponse;
  confirmed_matches: RecommendationCandidate[];
  needs_confirmation: RecommendationCandidate[];
  high_impact_disclosures: string[];
  relaxation_proposals: Array<{ proposal_id: string; field: string; label: string; current_value: string | null; proposed_value: string; explanation: string; acceptance_message: string }>;
  next_question: { field: string; question: string; reason: string; affected_candidate_count: number } | null;
  summary_text: string;
  advisor?: { policy_version: string; action: "ask" | "confirm" | "advise" | "recommend" | "preview" | "no_suitable_candidates"; summary: string } | null;
  alternatives?: RecommendationCandidate[];
  preview?: RecommendationCandidate[];
};

export function recommendationCandidates(value: RecommendationExperience): RecommendationCandidate[] {
  const cards = [...value.confirmed_matches, ...(value.alternatives ?? []), ...(value.preview ?? []), ...value.needs_confirmation];
  // The backend supplies presentation order across evidence categories. A soft
  // price tradeoff can lead without acquiring a confirmed-match badge.
  const order = new Map(value.search_result.listings.map((listing, index) => [listing.listing_id, index]));
  return cards.sort((a, b) => (order.get(a.listing.listing_id) ?? Number.MAX_SAFE_INTEGER)
    - (order.get(b.listing.listing_id) ?? Number.MAX_SAFE_INTEGER));
}

export function hasCommuteRequirement(session: { constraints: RentalConstraint[] }): boolean {
  // Presentation relevance only. The API still owns authorization and routes.
  return session.constraints.some((constraint) => ["destination", "school", "workplace", "commute"].includes(constraint.kind));
}

export type SearchSession = {
  taskId?: string;
  preferenceRevision?: number;
  profile: "student" | "professional" | "family" | "general";
  constraints: RentalConstraint[];
  listings: MockListing[];
  evaluations: ListingEvaluation[];
  normalizedListings: BackendListing[];
  searchWasBroadened: boolean;
  total: number;
  nextCursor: string | null;
  unavailableDimensions: string[];
  recommendation?: RecommendationExperience;
};

// Admit only the server-fenced observation protocol and exact candidate receipts.
export function hasCurrentObservedRoutes(value?: RecommendationExperience): boolean {
  if (!value) return false;
  const b = value.binding;
  const refs = Object.entries(b.route_evidence_revisions ?? {});
  return b.route_policy_version === "conversation-route-observation-v1" &&
    b.context_current === true && Boolean(b.expires_at && Date.parse(b.expires_at) > Date.now()) &&
    refs.length > 0 && refs.every(([listing, receipt]) => recommendationCandidates(value)
      .some((candidate) => candidate.listing.listing_id === listing && candidate.route_evidence_id === receipt));
}

// Presentation guard only: never re-screen or rewrite a historical snapshot.
export function isHistoricalSearchSession(session: SearchSession | null): boolean {
  if (!session) return false;
  if (session.recommendation) {
    const { binding, advisor } = session.recommendation;
    if (binding.context_current === false || (Object.keys(binding.route_evidence_revisions ?? {}).length > 0 && (!hasCurrentObservedRoutes(session.recommendation) && (!binding.route_context_id || binding.route_policy_version !== "advisor-route-v1")))) return true;
    if (advisor) return binding.score_version !== "advisor-ordinal-v1" || !["advisor-policy-v12", "conversation-agent-v1"].includes(advisor.policy_version) || !["advisor-ranking-v3", "advisor-ranking-v4", "advisor-ranking-v5", "advisor-ranking-v6"].includes(binding.ranking_policy_version ?? "") || (!binding.expires_at || !Number.isFinite(Date.parse(binding.expires_at)) || Date.parse(binding.expires_at) <= Date.now());
    return true; // legacy snapshots lack the current advisor policy/evidence binding
  }
  return session.normalizedListings.some((listing) => listing.score_version !== "m05-score-v4");
}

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
  if (constraint.kind === "household") {
    const target = constraint.numericValue ?? Number(constraint.value.match(/\d+/)?.[0]);
    return Number.isFinite(target) ? { criterion_id: `constraint-${index}`, kind, type: "minimum_supported_occupants", target } : null;
  }
  if (constraint.kind === "property") {
    const value = constraint.value.toLowerCase();
    const canonical = value.split(",");
    const types = canonical.every((item) => ["condominium", "apartment", "hdb_block", "landed", "other"].includes(item)) ? canonical : value.includes("condo") || value.includes("公寓") ? ["condominium", "apartment"] : value.includes("hdb") || value.includes("组屋") ? ["hdb_block"] : value.includes("landed") || value.includes("有地") ? ["landed"] : [];
    return types.length ? { criterion_id: `constraint-${index}`, kind, type: "accepted_property_types", target: types } : null;
  }
  if (constraint.kind === "moveIn" && /^\d{4}-\d{2}-\d{2}$/.test(constraint.value)) return { criterion_id: `constraint-${index}`, kind, type: "latest_acceptable_availability_date", target: constraint.value };
  if (constraint.kind === "furnishing") return { criterion_id: `constraint-${index}`, kind, type: "furnishing_requirement", target: constraint.value };
  if (constraint.kind === "privacy") return { criterion_id: `constraint-${index}`, kind, type: "rental.privacy", target: constraint.value };
  if (constraint.kind === "lease") return { criterion_id: `constraint-${index}`, kind, type: "lease.term", target: constraint.value };
  if (constraint.kind === "mrt" || constraint.kind === "commute") return { criterion_id: `constraint-${index}`, kind, type: constraint.kind === "mrt" ? "transit.mrt" : "commute.max_minutes", target: constraint.numericValue ?? constraint.value };
  return null;
}

function evaluationFor(listing: BackendListing): ListingEvaluation {
  const constraintEvals: ConstraintEval[] = listing.screening.decisions.map((decision) => ({
    kind: decision.type === "maximum_monthly_rent_sgd" ? "budget" : decision.type === "minimum_bedroom_count" ? "bedrooms" : decision.type === "transit.mrt" ? "mrt" : decision.type === "commute.max_minutes" ? "commute" : ["accepted_furnished_statuses", "furnishing"].includes(decision.type) ? "furnishing" : "moveIn",
    label: decision.criterion_id,
    strength: decision.kind === "HARD" ? "hard" : "soft",
    status: decision.status === "HARD_PASS" || decision.status === "SOFT_MATCH" ? "pass" : decision.status === "HARD_FAIL" || decision.status === "SOFT_MISS" ? "fail" : "missing",
    detail: decision.explanation,
  }));
  const hasMissingFacts = Object.values(listing.field_statuses).some((value) => value !== "PRESENT");
  const status = listing.screening.overall_hard_outcome === "HARD_FAIL"
    ? "rejected"
    : listing.eligibility === "needs_confirmation"
      ? "incomplete"
      : "viable";
  return { listingId: listing.listing_id, status, constraintEvals, hasWarnings: hasMissingFacts };
}

function mockListingFor(listing: BackendListing): MockListing {
  const missingFields = listing.missing_fields;
  return {
    id: listing.listing_id,
    title: listing.title ?? "Untitled listing",
    description: listing.description,
    price: listing.monthly_rent_sgd ?? 0,
    bedrooms: listing.bedrooms ?? 0,
    bedroomsKnown: listing.bedrooms != null && listing.field_statuses.bedrooms === "PRESENT",
    bathrooms: listing.bathrooms,
    floorAreaSqft: listing.floor_area_sqft,
    furnishing: listing.furnished_status,
    area: listing.address ?? "Singapore",
    propertyType: listing.property_type === "condominium" ? "Condo" : listing.property_type === "hdb_block" ? "HDB" : listing.property_type === "landed" ? "Landed" : listing.property_type === "apartment" ? "Apartment" : "NA",
    commuteMinutes: null,
    leaseMonths: 0,
    petPolicy: null,
    moveInAvailable: listing.availability_text ?? listing.availability_date,
    maxOccupants: listing.max_occupants,
    sources: [listing.source_name],
    duplicateKey: listing.listing_id,
    warnings: missingFields.length ? ["Some normalized listing facts are unavailable."] : [],
    missingFields,
    observationId: listing.observation_id,
    sourceUrl: listing.source_url,
    isActive: listing.is_active,
    isLatestObservation: listing.is_latest_observation,
    fieldStatuses: listing.field_statuses,
    media: listing.media.map((item) => ({ type: item.media_type, mediaId: item.media_id, url: null, scope: item.media_scope, sourceUrl: item.source_url })),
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
    rentVerified: listing.monthly_rent_sgd != null,
    advisorGroup: listing.advisor_group ?? undefined,
    recommendationScore: listing.advisor_group ? undefined : Math.round(listing.deterministic_score),
    recommendationReasons: listing.match_reasons.map((reason) => reason.explanation),
  };
}

export function searchSessionFromBackend(
  payload: BackendSearchResponse,
  constraints: RentalConstraint[],
  profile: SearchSession["profile"],
  authority?: Pick<SearchSession, "taskId" | "preferenceRevision">,
): SearchSession {
  return {
    ...authority,
    profile,
    constraints,
    listings: payload.listings.map(mockListingFor),
    evaluations: payload.listings.map(evaluationFor),
    normalizedListings: payload.listings,
    searchWasBroadened: false,
    total: payload.total ?? payload.listings.length,
    nextCursor: payload.next_cursor ?? null,
    unavailableDimensions: payload.unavailable_dimensions ?? [],
  };
}

export function searchSessionFromRecommendation(
  recommendation: RecommendationExperience,
  constraints: RentalConstraint[],
  profile: SearchSession["profile"],
): SearchSession {
  const session = searchSessionFromBackend(recommendation.search_result, constraints, profile, {
    taskId: recommendation.binding.task_id,
    preferenceRevision: recommendation.binding.preference_revision,
  });
  if (recommendation.advisor) {
    const cards = recommendationCandidates(recommendation);
    session.listings = session.listings.map((listing) => {
      const card = cards.find((candidate) => candidate.listing.listing_id === listing.id);
      return { ...listing, advisorGroup: recommendation.advisor?.action === "preview" ? "pending" as const : listing.advisorGroup, recommendationReasons: card ? [...(card.why_suitable ? [`候选依据：${card.why_suitable}`] : []), ...card.satisfied.map((reason) => `资料对照：${reason}`), ...card.tradeoffs.map((reason) => `取舍：${reason}`), ...card.unknowns.map((reason) => `待核实：${reason}`), ...(card.next_verification ? [`下一步：${card.next_verification}`] : [])] : [] };
    });
  }
  return { ...session, recommendation };
}

export async function runSearch(constraints: RentalConstraint[], profile: SearchSession["profile"] = "general"): Promise<SearchSession> {
  const mappedCriteria = constraints.map((constraint, index) => ({ constraint, criterion: criterionFor(constraint, index) }));
  const criteria = mappedCriteria.map(({ criterion }) => criterion).filter((criterion): criterion is BackendCriterion => criterion !== null);
  // MRT is a transport preference, not an address. Sending values such as
  // "must be near MRT" to the address ILIKE filter guarantees zero results.
  const locations = constraints.filter((constraint) => constraint.strength === "hard" && ["area", "school", "workplace"].includes(constraint.kind)).map((constraint) => constraint.value);
  const softLocations = constraints.filter((constraint) => constraint.strength === "soft" && ["area", "school", "workplace"].includes(constraint.kind)).map((constraint) => constraint.value);
  const rentalMode = constraints.find((constraint) => constraint.kind === "rentalMode")?.value;
  const requireMedia = constraints.some((constraint) => constraint.kind === "media" && constraint.value === "required");
  const search = async (searchLocations: string[]) => {
    const response = await authorizedUserFetch("/api/v1/listings/search", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ criteria, locations: searchLocations, soft_locations: softLocations, rental_mode: rentalMode === "shared" ? "shared" : rentalMode === "whole_unit" ? "whole_unit" : null, require_media: requireMedia, limit: 50, rule_set_version: "m05-search-v1" }) });
    if (!response.ok) throw new Error(`Search API failed (${response.status}).`);
    return response.json() as Promise<BackendSearchResponse>;
  };
  const payload = await search(locations);
  const searchWasBroadened = false;
  const unverifiedLabels = constraints
    .filter((constraint) => ["lease", "pets", "amenities"].includes(constraint.kind))
    .map((constraint) => constraint.label);
  const listings = payload.listings.map(mockListingFor).map((listing) => ({
    ...listing,
    warnings: unverifiedLabels.length
      ? [...listing.warnings, `Not verified by current inventory: ${unverifiedLabels.join(", ")}.`]
      : listing.warnings,
  }));
  return {
    profile,
    constraints,
    listings,
    evaluations: payload.listings.map(evaluationFor),
    normalizedListings: payload.listings,
    searchWasBroadened,
    total: payload.total ?? payload.listings.length,
    nextCursor: payload.next_cursor ?? null,
    unavailableDimensions: payload.unavailable_dimensions ?? [],
  };
}

export async function loadMoreSearch(session: SearchSession): Promise<SearchSession> {
  if (!session.nextCursor) return session;
  const mappedCriteria = session.constraints.map((constraint, index) => criterionFor(constraint, index)).filter((criterion): criterion is BackendCriterion => criterion !== null);
  const locations = session.constraints.filter((constraint) => constraint.strength === "hard" && ["area", "school", "workplace"].includes(constraint.kind)).map((constraint) => constraint.value);
  const softLocations = session.constraints.filter((constraint) => constraint.strength === "soft" && ["area", "school", "workplace"].includes(constraint.kind)).map((constraint) => constraint.value);
  const rentalMode = session.constraints.find((constraint) => constraint.kind === "rentalMode")?.value;
  const requireMedia = session.constraints.some((constraint) => constraint.kind === "media" && constraint.value === "required");
  const response = await authorizedUserFetch("/api/v1/listings/search", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ advisor_policy: Boolean(session.recommendation?.advisor), priority: session.constraints.find((constraint) => constraint.kind === "priority")?.value ?? null, criteria: mappedCriteria, locations, soft_locations: softLocations, rental_mode: rentalMode === "shared" ? "shared" : rentalMode === "whole_unit" ? "whole_unit" : null, require_media: requireMedia, limit: 50, cursor: session.nextCursor, rule_set_version: "m05-search-v1" }),
  });
  if (!response.ok) throw new Error(`Search API failed (${response.status}).`);
  const payload = await response.json() as BackendSearchResponse;
  const incoming = searchSessionFromBackend(payload, session.constraints, session.profile);
  const seen = new Set(session.listings.map((listing) => listing.id));
  return {
    ...session,
    listings: [...session.listings, ...incoming.listings.filter((listing) => !seen.has(listing.id))],
    evaluations: [...session.evaluations, ...incoming.evaluations.filter((evaluation) => !seen.has(evaluation.listingId))],
    normalizedListings: [...session.normalizedListings, ...incoming.normalizedListings.filter((listing) => !seen.has(listing.listing_id))],
    total: incoming.total,
    nextCursor: incoming.nextCursor,
    unavailableDimensions: incoming.unavailableDimensions,
  };
}

export async function getRentalChatReply(message: string, taskId: string, clientMessageId: string, basePreferenceRevision: number): Promise<{ reply: string; model: string; extractionStatus: RentalExtractionStatus; profile: "student" | "professional" | "family" | "general"; ready: boolean; constraints: RentalConstraint[]; preferenceRevision: number; preferenceState: Record<string, unknown>; clientMessageId: string; replayed: boolean; workflowRunId: string | null; searchResult: BackendSearchResponse | null; recommendation: RecommendationExperience | null }> {
  const request = () => authorizedUserFetch("/api/v1/rental-chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message, task_id: taskId, client_message_id: clientMessageId, base_preference_revision: basePreferenceRevision }),
    });
  let response: Response;
  try { response = await request(); }
  catch { response = await request(); }
  if (!response.ok) throw await chatFailure(response);
  const payload = await response.json() as { reply?: string; model?: string; extraction_status?: RentalExtractionStatus; fallback_used?: boolean; profile?: "student" | "professional" | "family" | "general"; ready?: boolean; constraints?: RentalConstraint[]; preference_revision?: number; preference_state?: Record<string, unknown>; client_message_id?: string; replayed?: boolean; workflow_run_id?: string | null; search_result?: BackendSearchResponse | null; recommendation?: RecommendationExperience | null };
  if (!payload.reply || !payload.model || !payload.profile || !Array.isArray(payload.constraints) || typeof payload.ready !== "boolean" || typeof payload.preference_revision !== "number" || !payload.preference_state || !payload.client_message_id) throw new Error("Rental assistant returned an invalid response.");
  return { reply: payload.reply, model: payload.model, extractionStatus: payload.extraction_status === "control" || payload.extraction_status === "rules" || payload.extraction_status === "unparsed" ? payload.extraction_status : payload.fallback_used && !payload.extraction_status ? "rules" : "model", profile: payload.profile, ready: payload.ready, constraints: payload.constraints, preferenceRevision: payload.preference_revision, preferenceState: payload.preference_state, clientMessageId: payload.client_message_id, replayed: payload.replayed === true, workflowRunId: payload.workflow_run_id ?? null, searchResult: payload.search_result ?? null, recommendation: payload.recommendation ?? null };
}

export async function getCurrentRecommendation(taskId: string): Promise<RecommendationExperience | null> {
  const response = await authorizedUserFetch(`/api/v1/recommendations/current?task_id=${encodeURIComponent(taskId)}`);
  if (response.status === 204) return null;
  if (!response.ok) throw new Error(`Recommendation restore failed (${response.status}).`);
  return response.json() as Promise<RecommendationExperience>;
}

export async function getOneShotRentalFilter(message: string): Promise<{ model: string; profile: "student" | "professional" | "family" | "general"; constraints: RentalConstraint[] }> {
  const response = await authorizedUserFetch("/api/v1/rental-chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ messages: [{ role: "user", content: message }] }),
  });
  if (!response.ok) throw new Error(`Rental assistant unavailable (${response.status}).`);
  const payload = await response.json() as { model?: string; profile?: "student" | "professional" | "family" | "general"; constraints?: RentalConstraint[] };
  if (!payload.model || !payload.profile || !Array.isArray(payload.constraints)) throw new Error("Rental assistant returned an invalid response.");
  return { model: payload.model, profile: payload.profile, constraints: payload.constraints };
}

export function saveSearchSession(session: SearchSession) { window.sessionStorage.setItem(SEARCH_SESSION_KEY, JSON.stringify(withoutMediaUrls(session))); }
export function loadSearchSession(): SearchSession | null { const value = window.sessionStorage.getItem(SEARCH_SESSION_KEY); return value ? withoutMediaUrls(JSON.parse(value) as SearchSession) : null; }

export function rentalValueLabel(value: string): string {
  if (value.includes(",")) return value.split(",").map(rentalValueLabel).join(" / ");
  return ({ price: "价格", comfort: "居住条件", commute: "通勤", flexible: "可商量", hdb_block: "HDB", condominium: "Condo", landed: "Landed", whole_unit: "整租", shared: "租房间", private_room: "独享卧室", shared_room: "搭房", bedspace: "床位", any: "不限" } as Record<string,string>)[value] ?? value;
}
