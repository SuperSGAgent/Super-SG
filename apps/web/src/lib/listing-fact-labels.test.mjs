import assert from "node:assert/strict";
import test from "node:test";
import { bedroomCountLabel, monthlyRentLabel } from "./listing-fact-labels.ts";

test("missing and uncertain bedroom counts never become a studio", () => {
  assert.equal(bedroomCountLabel({ bedrooms: null }), "卧室数待核实");
  assert.equal(bedroomCountLabel({ bedrooms: 0, bedroomsKnown: false }), "卧室数待核实");
  for (const status of ["MISSING", "AMBIGUOUS", "INVALID"]) {
    assert.equal(bedroomCountLabel({ bedrooms: 0, fieldStatuses: { bedrooms: status } }), "卧室数待核实");
  }
  // Persisted legacy search views contain a zero placeholder and field statuses.
  assert.equal(bedroomCountLabel({ bedrooms: 0, fieldStatuses: {} }), "卧室数待核实");
});

test("a known count is displayed literally without inferring rental type", () => {
  assert.equal(bedroomCountLabel({ bedrooms: 0, fieldStatuses: { bedrooms: "PRESENT" } }), "0 间卧室");
  assert.equal(bedroomCountLabel({ bedrooms: 2 }), "2 间卧室");
});

test("unverified rent placeholders stay unknown on every listing surface", () => {
  assert.equal(monthlyRentLabel({ price: 0, rentVerified: false }), "月租待核实");
  for (const status of ["MISSING", "AMBIGUOUS", "INVALID"]) {
    assert.equal(monthlyRentLabel({ price: 900, fieldStatuses: { monthly_rent_sgd: status } }), "月租待核实");
  }
  assert.equal(monthlyRentLabel({ price: 0, fieldStatuses: {} }), "月租待核实");
  assert.equal(monthlyRentLabel({ price: 1200, rentVerified: true, fieldStatuses: { monthly_rent_sgd: "PRESENT" } }), "S$1,200/月");
});
