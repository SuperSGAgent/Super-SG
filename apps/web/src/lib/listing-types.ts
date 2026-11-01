export type PropertyType = "Condo" | "HDB" | "Apartment" | "Landed" | "NA";
export type PetPolicy = "cats" | "dogs" | "any" | "none";
export type ListingStatus = "viable" | "rejected" | "incomplete";
export type EvalStatus = "pass" | "fail" | "missing";
export type ConstraintStrength = "hard" | "soft";
export type SortMode = "recommended" | "price-asc" | "price-desc" | "commute-asc";
export type StatusFilter = "all" | ListingStatus;

export interface MockListing {
  id: string;
  title: string;
  description?: string | null;
  price: number;
  rentVerified?: boolean;
  advisorGroup?: "primary" | "alternative" | "pending";
  bedrooms: number;
  bedroomsKnown?: boolean;
  bathrooms?: number | null;
  floorAreaSqft?: number | null;
  furnishing?: string | null;
  area: string;
  propertyType: PropertyType;
  commuteMinutes: number | null;
  leaseMonths: number;
  petPolicy: PetPolicy | null;
  moveInAvailable: string | null;
  maxOccupants?: number | null;
  sources: string[];
  duplicateKey: string;
  warnings: string[];
  missingFields: string[];
  observationId?: string;
  sourceUrl?: string | null;
  isActive?: boolean;
  isLatestObservation?: boolean;
  fieldStatuses?: Record<string, "PRESENT" | "MISSING" | "AMBIGUOUS" | "INVALID">;
  media?: Array<{ type: "image" | "video"; mediaId?: string; url?: string | null; scope?: "unit" | "development"; sourceUrl?: string | null }>;
  recommendationScore?: number;
  recommendationReasons?: string[];
  screening?: {
    overallHardOutcome: string;
    decisions: Array<{ criterionId: string; kind: "HARD" | "SOFT"; type: string; status: string; explanation: string }>;
  };
}

export interface RentalConstraint {
  kind: ConstraintKind;
  label: string;
  value: string;
  strength: ConstraintStrength;
  numericValue?: number;
  field?: string;
  sourceMessageId?: string;
}

export type ConstraintKind =
  | "budget"
  | "bedrooms"
  | "area"
  | "commute"
  | "moveIn"
  | "lease"
  | "property"
  | "pets"
  | "rentalMode"
  | "privacy"
  | "household"
  | "school"
  | "workplace"
  | "destination"
  | "frequency"
  | "mrt"
  | "amenities"
  | "furnishing"
  | "priority"
  | "media";

export interface ConstraintEval {
  kind: ConstraintKind;
  label: string;
  strength: ConstraintStrength;
  status: EvalStatus;
  detail: string;
}

export interface ListingEvaluation {
  listingId: string;
  status: ListingStatus;
  constraintEvals: ConstraintEval[];
  hasWarnings: boolean;
}

export interface DuplicateGroup {
  key: string;
  listingIds: string[];
  sources: string[];
}

export interface ResultsSummary {
  total: number;
  viable: number;
  rejected: number;
  incomplete: number;
  shortlisted: number;
}

export type DemoState = "populated" | "loading" | "empty" | "error" | "no-viable";
