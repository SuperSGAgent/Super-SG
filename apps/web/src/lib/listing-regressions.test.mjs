import assert from "node:assert/strict";
import test from "node:test";
import { evaluateAllListings, evaluateListing } from "./listing-evaluation.ts";
import { MOCK_CONSTRAINTS, MOCK_LISTINGS } from "./mock-listings.ts";
import { deriveNoViableListings, filterListings, summarizeListings } from "./listing-results.ts";

const baseListing = {
  id: "regression-listing",
  title: "Regression listing",
  price: 3000,
  bedrooms: 2,
  area: "CBD",
  propertyType: "Condo",
  commuteMinutes: 20,
  leaseMonths: 12,
  petPolicy: "cats",
  moveInAvailable: "2026-09-01",
  sources: ["Mock"],
  duplicateKey: "regression",
  warnings: [],
  missingFields: [],
};

test("evaluation-produced missing facts classify a listing as incomplete", () => {
  const evaluation = evaluateListing(baseListing, [{
    kind: "budget",
    label: "Budget",
    value: "unknown",
    strength: "hard",
  }]);
  assert.equal(evaluation.constraintEvals[0].status, "missing");
  assert.equal(evaluation.status, "incomplete");
});

test("static and evaluation-produced missing facts share incomplete classification", () => {
  const evaluation = evaluateListing({ ...baseListing, missingFields: ["moveInAvailable"] }, [{
    kind: "budget",
    label: "Budget",
    value: "unknown",
    strength: "hard",
  }]);
  assert.equal(evaluation.constraintEvals[0].status, "missing");
  assert.equal(evaluation.status, "incomplete");
});

test("summary, filter, and no-viable state share one evaluated dataset", () => {
  const viable = evaluateListing({ ...baseListing, id: "viable" }, [{
    kind: "budget", label: "Budget", value: "S$3,500/month", strength: "hard", numericValue: 3500,
  }]);
  const incomplete = evaluateListing({ ...baseListing, id: "incomplete", missingFields: ["moveInAvailable"] }, [{
    kind: "budget", label: "Budget", value: "unknown", strength: "hard",
  }]);
  const rejected = evaluateListing({ ...baseListing, id: "rejected", price: 5000 }, [{
    kind: "budget", label: "Budget", value: "S$3,500/month", strength: "hard", numericValue: 3500,
  }]);
  const listings = [
    { ...baseListing, id: "viable" },
    { ...baseListing, id: "incomplete", missingFields: ["moveInAvailable"] },
    { ...baseListing, id: "rejected", price: 5000 },
  ];
  const evaluations = new Map([["viable", viable], ["incomplete", incomplete], ["rejected", rejected]]);
  const noViable = deriveNoViableListings(listings, evaluations);
  const summary = summarizeListings(noViable, evaluations, new Set());
  assert.deepEqual(noViable.map(({ id }) => id), ["incomplete", "rejected"]);
  assert.equal(summary.viable, 0);
  assert.equal(summary.incomplete, 1);
  assert.equal(summary.rejected, 1);
  assert.equal(filterListings(noViable, evaluations, "incomplete", "all").length, summary.incomplete);
});

test("production mock results expose an observable incomplete listing", () => {
  const evaluations = evaluateAllListings(MOCK_LISTINGS, MOCK_CONSTRAINTS);
  const incomplete = MOCK_LISTINGS.find(({ id }) => id === "listing-009");
  const evaluation = evaluations.get("listing-009");

  assert.ok(incomplete);
  assert.ok(evaluation);
  assert.equal(evaluation.status, "incomplete");
  assert.equal(evaluation.constraintEvals.filter(({ strength, status }) => strength === "hard" && status === "fail").length, 0);
  assert.ok(evaluation.constraintEvals.some(({ kind, status }) => kind === "pets" && status === "missing"));

  const summary = summarizeListings(MOCK_LISTINGS, evaluations, new Set());
  assert.equal(summary.incomplete, 1);
  assert.equal(filterListings(MOCK_LISTINGS, evaluations, "incomplete", "all").map(({ id }) => id).includes("listing-009"), true);
  assert.ok(incomplete.missingFields.includes("petPolicy"));
  assert.ok(incomplete.missingFields.includes("moveInAvailable"));
});
