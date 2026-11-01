import type { MockListing } from "./listing-types";

type BedroomFacts = {
  bedrooms: number | null;
  bedroomsKnown?: boolean;
  fieldStatuses?: MockListing["fieldStatuses"];
};

// Bedroom count does not establish a rental type (for example, a studio).
export function bedroomCountLabel(listing: BedroomFacts): string {
  if (listing.bedrooms == null || listing.bedroomsKnown === false
    || (listing.fieldStatuses && listing.fieldStatuses.bedrooms !== "PRESENT")
    || !Number.isInteger(listing.bedrooms) || listing.bedrooms < 0) {
    return "卧室数待核实";
  }
  return `${listing.bedrooms} 间卧室`;
}

export function monthlyRentLabel(listing: Pick<MockListing, "price" | "rentVerified" | "fieldStatuses">): string {
  if (listing.rentVerified === false || !Number.isFinite(listing.price)
    || (listing.fieldStatuses && listing.fieldStatuses.monthly_rent_sgd !== "PRESENT")) {
    return "月租待核实";
  }
  return `S$${listing.price.toLocaleString("en-SG")}/月`;
}
