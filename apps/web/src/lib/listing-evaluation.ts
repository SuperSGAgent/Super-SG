import type {
  ConstraintEval,
  ConstraintKind,
  ListingEvaluation,
  MockListing,
  RentalConstraint,
} from "@/lib/listing-types";
import { CBD_AREA_NAMES } from "./mock-listings.ts";

function evalBudget(
  listing: MockListing,
  constraint: RentalConstraint,
): ConstraintEval {
  if (constraint.numericValue == null) {
    return { kind: "budget", label: constraint.label, strength: constraint.strength, status: "missing", detail: "No budget constraint specified." };
  }
  const pass = listing.price <= constraint.numericValue;
  return {
    kind: "budget",
    label: constraint.label,
    strength: constraint.strength,
    status: pass ? "pass" : "fail",
    detail: pass
      ? `S$${listing.price.toLocaleString()}/month is within the S$${constraint.numericValue.toLocaleString()}/month budget.`
      : `S$${listing.price.toLocaleString()}/month exceeds the S$${constraint.numericValue.toLocaleString()}/month budget.`,
  };
}

function evalBedrooms(
  listing: MockListing,
  constraint: RentalConstraint,
): ConstraintEval {
  if (constraint.numericValue == null) {
    return { kind: "bedrooms", label: constraint.label, strength: constraint.strength, status: "missing", detail: "No bedroom requirement specified." };
  }
  const pass = listing.bedrooms >= constraint.numericValue;
  const listingLabel = listing.bedrooms === 0 ? "Studio" : `${listing.bedrooms} bedroom${listing.bedrooms === 1 ? "" : "s"}`;
  const requiredLabel = constraint.numericValue === 0 ? "studio" : `${constraint.numericValue} bedroom${constraint.numericValue === 1 ? "" : "s"}`;
  return {
    kind: "bedrooms",
    label: constraint.label,
    strength: constraint.strength,
    status: pass ? "pass" : "fail",
    detail: pass
      ? `${listingLabel} meets the ${requiredLabel} requirement.`
      : `${listingLabel} does not meet the ${requiredLabel} requirement.`,
  };
}

function evalArea(
  listing: MockListing,
  constraint: RentalConstraint,
): ConstraintEval {
  const isCBD = CBD_AREA_NAMES.has(listing.area);
  const wantsCBD = /CBD/i.test(constraint.value);
  if (!wantsCBD) {
    return { kind: "area", label: constraint.label, strength: constraint.strength, status: "pass", detail: `Located in ${listing.area}.` };
  }
  const pass = isCBD;
  return {
    kind: "area",
    label: constraint.label,
    strength: constraint.strength,
    status: pass ? "pass" : "fail",
    detail: pass
      ? `${listing.area} is within the preferred CBD area.`
      : `${listing.area} is outside the preferred CBD area.`,
  };
}

function evalCommute(
  listing: MockListing,
  constraint: RentalConstraint,
): ConstraintEval {
  if (constraint.numericValue == null || listing.commuteMinutes == null) {
    return { kind: "commute", label: constraint.label, strength: constraint.strength, status: "missing", detail: "Verified commute time is not available for this listing." };
  }
  const pass = listing.commuteMinutes <= constraint.numericValue;
  return {
    kind: "commute",
    label: constraint.label,
    strength: constraint.strength,
    status: pass ? "pass" : "fail",
    detail: pass
      ? `${listing.commuteMinutes}-minute commute is within the ${constraint.numericValue}-minute target.`
      : `${listing.commuteMinutes}-minute commute exceeds the ${constraint.numericValue}-minute target.`,
  };
}

function evalPets(
  listing: MockListing,
  constraint: RentalConstraint,
): ConstraintEval {
  if (listing.petPolicy === null) {
    return { kind: "pets", label: constraint.label, strength: constraint.strength, status: "missing", detail: "Pet policy is not provided by the mock source." };
  }
  const wantsCats = /cat/i.test(constraint.value);
  const wantsDogs = /dog/i.test(constraint.value);
  let pass = false;
  if (wantsCats) pass = listing.petPolicy === "cats" || listing.petPolicy === "any";
  else if (wantsDogs) pass = listing.petPolicy === "dogs" || listing.petPolicy === "any";
  else pass = true;
  const policyLabel = listing.petPolicy === "any" ? "Pets allowed" : listing.petPolicy === "cats" ? "Cats allowed" : listing.petPolicy === "dogs" ? "Dogs allowed" : "No pets";
  return {
    kind: "pets",
    label: constraint.label,
    strength: constraint.strength,
    status: pass ? "pass" : "fail",
    detail: pass
      ? `${policyLabel} meets the requirement.`
      : `${policyLabel} does not meet the requirement.`,
  };
}

function evalPropertyType(
  listing: MockListing,
  constraint: RentalConstraint,
): ConstraintEval {
  const wanted = constraint.value.trim();
  if (!wanted) {
    return { kind: "property", label: constraint.label, strength: constraint.strength, status: "missing", detail: "No property type requirement specified." };
  }
  const pass = listing.propertyType.toLowerCase() === wanted.toLowerCase();
  return {
    kind: "property",
    label: constraint.label,
    strength: constraint.strength,
    status: pass ? "pass" : "fail",
    detail: pass
      ? `${listing.propertyType} matches the preferred type.`
      : `${listing.propertyType} does not match the preferred ${wanted}.`,
  };
}

function evalLease(
  listing: MockListing,
  constraint: RentalConstraint,
): ConstraintEval {
  if (constraint.numericValue == null) {
    return { kind: "lease", label: constraint.label, strength: constraint.strength, status: "missing", detail: "No lease duration specified." };
  }
  const pass = listing.leaseMonths >= constraint.numericValue;
  return {
    kind: "lease",
    label: constraint.label,
    strength: constraint.strength,
    status: pass ? "pass" : "fail",
    detail: pass
      ? `${listing.leaseMonths}-month lease meets the requirement.`
      : `${listing.leaseMonths}-month lease is shorter than required.`,
  };
}

function evalMoveIn(
  listing: MockListing,
  constraint: RentalConstraint,
): ConstraintEval {
  if (listing.moveInAvailable === null) {
    return { kind: "moveIn", label: constraint.label, strength: constraint.strength, status: "missing", detail: "Move-in date is not provided by the mock source." };
  }
  return {
    kind: "moveIn",
    label: constraint.label,
    strength: constraint.strength,
    status: "pass",
    detail: `Available from ${listing.moveInAvailable}.`,
  };
}

const evaluators: Partial<Record<ConstraintKind, (listing: MockListing, constraint: RentalConstraint) => ConstraintEval>> = {
  budget: evalBudget,
  bedrooms: evalBedrooms,
  area: evalArea,
  commute: evalCommute,
  pets: evalPets,
  property: evalPropertyType,
  lease: evalLease,
  moveIn: evalMoveIn,
};

export function evaluateListing(
  listing: MockListing,
  constraints: RentalConstraint[],
): ListingEvaluation {
  const constraintEvals = constraints.map((constraint) => {
    const evaluator = evaluators[constraint.kind];
    return evaluator ? evaluator(listing, constraint) : {
      kind: constraint.kind,
      label: constraint.label,
      strength: constraint.strength,
      status: "missing" as const,
      detail: "No evaluation logic for this constraint kind.",
    };
  });

  const hasHardFail = constraintEvals.some(
    (e) => e.strength === "hard" && e.status === "fail",
  );
  const hasMissing = listing.missingFields.length > 0
    || constraintEvals.some((evaluation) => evaluation.status === "missing");

  let status: ListingEvaluation["status"];
  if (hasHardFail) status = "rejected";
  else if (hasMissing) status = "incomplete";
  else status = "viable";

  return {
    listingId: listing.id,
    status,
    constraintEvals,
    hasWarnings: listing.warnings.length > 0,
  };
}

export function evaluateAllListings(
  listings: MockListing[],
  constraints: RentalConstraint[],
): Map<string, ListingEvaluation> {
  const results = new Map<string, ListingEvaluation>();
  for (const listing of listings) {
    results.set(listing.id, evaluateListing(listing, constraints));
  }
  return results;
}
