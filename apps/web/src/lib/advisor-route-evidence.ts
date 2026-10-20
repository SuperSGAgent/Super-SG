import type { AdvisorRouteBatch } from "@/lib/commute-api";

/** Expose only current evidence bound to the recommendation's disclosed cards. */
export function disclosedRouteEvidence(batch: AdvisorRouteBatch | null, now = Date.now()) {
  const recommendation = batch?.recommendation;
  if (!batch || !recommendation?.binding.expires_at || !(Date.parse(recommendation.binding.expires_at) > now) || batch.status !== "completed" || !recommendation || recommendation.binding.context_current === false || recommendation.binding.route_context_id !== batch.id || recommendation.binding.route_policy_version !== "advisor-route-v1" || recommendation.binding.preference_revision !== batch.preference_revision || (recommendation.binding.feedback_revision ?? 0) !== (batch.feedback_revision ?? 0)) return [];
  return recommendation.search_result.listings.slice(0, 3).flatMap((listing) => {
    const route = batch.routes.find((route) => route.listing_id === listing.listing_id && route.cache_id === recommendation.binding.route_evidence_revisions?.[listing.listing_id] && Date.parse(route.expires_at) > now);
    return route ? [{ title: listing.title ?? "待核实房源", route }] : [];
  });
}
