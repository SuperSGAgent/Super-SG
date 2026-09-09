import type {
  ListingEvaluation,
  MockListing,
  PropertyType,
  ResultsSummary,
  SortMode,
  StatusFilter,
} from "./listing-types";

export type PropertyFilter = "all" | PropertyType;

const STATUS_ORDER: Record<ListingEvaluation["status"], number> = {
  viable: 0,
  incomplete: 1,
  rejected: 2,
};

export function deriveNoViableListings(
  listings: readonly MockListing[],
  evaluations: ReadonlyMap<string, ListingEvaluation>,
): MockListing[] {
  return listings.filter((listing) => evaluations.get(listing.id)?.status !== "viable");
}

export function filterListings(
  listings: readonly MockListing[],
  evaluations: ReadonlyMap<string, ListingEvaluation>,
  status: StatusFilter,
  property: PropertyFilter,
): MockListing[] {
  return listings.filter((listing) =>
    (status === "all" || evaluations.get(listing.id)?.status === status)
    && (property === "all" || listing.propertyType === property),
  );
}

export function sortListings(
  listings: readonly MockListing[],
  evaluations: ReadonlyMap<string, ListingEvaluation>,
  mode: SortMode,
): MockListing[] {
  return [...listings].sort((a, b) => {
    if (mode === "recommended") {
      const statusDiff = STATUS_ORDER[evaluations.get(a.id)?.status ?? "rejected"]
        - STATUS_ORDER[evaluations.get(b.id)?.status ?? "rejected"];
      if (statusDiff !== 0) return statusDiff;
      const scoreDiff = (b.recommendationScore ?? 0) - (a.recommendationScore ?? 0);
      if (scoreDiff !== 0) return scoreDiff;
    }
    const valueDiff = mode === "price-desc"
      ? b.price - a.price
      : mode === "commute-asc"
        ? (a.commuteMinutes ?? Number.POSITIVE_INFINITY) - (b.commuteMinutes ?? Number.POSITIVE_INFINITY)
        : a.price - b.price;
    return valueDiff || a.id.localeCompare(b.id);
  });
}

export function summarizeListings(
  listings: readonly MockListing[],
  evaluations: ReadonlyMap<string, ListingEvaluation>,
  shortlist: ReadonlySet<string>,
): ResultsSummary {
  const summary: ResultsSummary = { total: listings.length, viable: 0, rejected: 0, incomplete: 0, shortlisted: 0 };
  const listingIds = new Set(listings.map(({ id }) => id));
  for (const listing of listings) {
    const status = evaluations.get(listing.id)?.status;
    if (status) summary[status] += 1;
  }
  for (const id of shortlist) {
    if (listingIds.has(id)) summary.shortlisted += 1;
  }
  return summary;
}
