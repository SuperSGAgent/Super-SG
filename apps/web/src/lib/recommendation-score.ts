import type { MockListing, RentalConstraint } from "./listing-types";

type Profile = "student" | "professional" | "family" | "general";
type Dimension = "price" | "location" | "comfort" | "readiness" | "confidence";

const PROFILE_WEIGHTS: Record<Profile, Record<Dimension, number>> = {
  student: { price: 35, location: 25, comfort: 15, readiness: 10, confidence: 15 },
  professional: { price: 20, location: 35, comfort: 20, readiness: 10, confidence: 15 },
  family: { price: 20, location: 20, comfort: 35, readiness: 10, confidence: 15 },
  general: { price: 25, location: 25, comfort: 25, readiness: 10, confidence: 15 },
};

function constraint(items: RentalConstraint[], kind: RentalConstraint["kind"]) {
  return items.find((item) => item.kind === kind);
}

export function scoreRecommendations(listings: MockListing[], constraints: RentalConstraint[], profile: Profile): MockListing[] {
  const priority = constraint(constraints, "priority")?.value;
  const weights = { ...PROFILE_WEIGHTS[profile] };
  if (priority === "price") weights.price += 20;
  if (priority === "comfort") weights.comfort += 20;
  if (priority === "commute") weights.location += 20;
  const weightTotal = Object.values(weights).reduce((sum, value) => sum + value, 0);
  const budget = constraint(constraints, "budget")?.numericValue;
  const requiredBedrooms = constraint(constraints, "bedrooms")?.numericValue;
  const household = constraint(constraints, "household")?.numericValue;
  const moveIn = constraint(constraints, "moveIn")?.value;
  const locationRequested = constraints.some((item) => ["area", "school", "workplace", "mrt"].includes(item.kind));

  return listings.map((listing) => {
    const price = budget && budget > 0 ? (listing.price <= budget ? 70 + Math.min(30, ((budget - listing.price) / budget) * 60) : 0) : 60;
    const location = locationRequested ? 85 : 60;
    const bedroomFit = requiredBedrooms == null ? 70 : Math.min(100, (listing.bedrooms / Math.max(1, requiredBedrooms)) * 85);
    const spaceFit = listing.floorAreaSqft && household ? Math.min(100, (listing.floorAreaSqft / Math.max(1, household * 180)) * 80) : 60;
    const furnishingFit = listing.furnishing ? 80 : 55;
    const comfort = bedroomFit * 0.5 + spaceFit * 0.35 + furnishingFit * 0.15;
    const readiness = !moveIn ? (listing.moveInAvailable ? 85 : 60) : listing.moveInAvailable ? (listing.moveInAvailable <= moveIn ? 100 : 0) : 45;
    const known = [listing.price > 0, listing.bedrooms >= 0, Boolean(listing.moveInAvailable), Boolean(listing.floorAreaSqft), Boolean(listing.furnishing), Boolean(listing.media?.length)].filter(Boolean).length;
    const confidence = 40 + known * 10;
    const dimensions = { price, location, comfort, readiness, confidence };
    const score = Math.round(Object.entries(weights).reduce((sum, [key, weight]) => sum + dimensions[key as Dimension] * weight, 0) / weightTotal);
    const reasons = [
      budget ? (listing.price <= budget ? `租金低于预算 S$${Math.round(budget - listing.price).toLocaleString()}` : "租金超过预算") : "尚未设置明确预算",
      locationRequested ? "地址通过目标区域候选筛选；实际通勤待验证" : "未指定目标区域",
      listing.floorAreaSqft ? `${listing.floorAreaSqft.toLocaleString()} sqft，可用于评估居住空间` : "面积资料未提供，不凭空评价舒适度",
    ];
    return { ...listing, recommendationScore: score, recommendationReasons: reasons };
  });
}
