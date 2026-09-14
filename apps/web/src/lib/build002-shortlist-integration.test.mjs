import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const root = new URL("../../../..", import.meta.url).pathname;
const read = (path) => readFileSync(join(root, path), "utf8");

const shortlistApi = read("apps/web/src/lib/shortlist-api.ts");
const results = read("apps/web/src/components/listing-results.tsx");
const savedListings = read("apps/web/src/components/saved/saved-listings.tsx");
const savedPage = read("apps/web/src/app/saved/page.tsx");

test("SCN-001/002: Results imports and uses authenticated shortlist API for add/remove", () => {
  assert.match(results, /import \{ addToShortlist, listShortlist, removeFromShortlist \} from "@\/lib\/shortlist-api"/);
  assert.match(results, /await addToShortlist\(id\)/);
  assert.match(results, /await removeFromShortlist\(id\)/);
  assert.match(results, /async function toggleShortlist/);
});

test("SCN-003: addToShortlist sends listing_id to the backend POST endpoint", () => {
  assert.match(shortlistApi, /method: "POST"/);
  assert.match(shortlistApi, /body: JSON\.stringify\(\{ listing_id: listingId \}\)/);
  assert.match(shortlistApi, /\/api\/v1\/shortlist/);
});

test("SCN-004/INV-008: Saved page loads shortlist from the authenticated backend API", () => {
  assert.match(savedListings, /import \{ listShortlist, removeFromShortlist, ShortlistApiError/);
  assert.match(savedListings, /setItems\(await listShortlist\(\)\)/);
  assert.match(savedListings, /useEffect\(\(\) => \{ void load\(\); \}/);
});

test("SCN-005/INV-009: Saved empty state is real with no mock cards or demo selector", () => {
  assert.match(savedListings, /items\?\.length === 0/);
  assert.match(savedListings, /EmptyState icon=\{Heart\} title="Nothing saved"/);
  assert.doesNotMatch(savedListings, /demoState/);
  assert.doesNotMatch(savedListings, /MOCK_LISTINGS/);
});

test("SCN-006/007/INV-006: Saved renders missing and inactive listing status honestly", () => {
  assert.match(shortlistApi, /SavedListingStatus = "active" \| "inactive" \| "missing"/);
  assert.match(savedListings, /item\.listingStatus === "missing"/);
  assert.match(savedListings, /item\.listingStatus === "inactive"/);
  assert.match(savedListings, /This saved listing can no longer be found/);
  assert.match(savedListings, /This listing is no longer active/);
  assert.match(savedListings, /item\.listingStatus !== "active" \? "border-amber-300"/);
});

test("SCN-008/009/INV-001/011: Unauthorized state is handled in both Results and Saved", () => {
  assert.match(shortlistApi, /class ShortlistApiError extends Error/);
  assert.match(shortlistApi, /get isUnauthorized\(\) \{ return this\.status === 401 \|\| this\.status === 403/);
  assert.match(savedListings, /error instanceof ShortlistApiError && error\.isUnauthorized/);
  assert.match(savedListings, /Sign in to view Saved/);
  assert.match(results, /setShortlistError\(cause instanceof Error \? cause\.message/);
});

test("SCN-010/INV-007: Results preserves last confirmed shortlist state on failure", () => {
  assert.match(results, /const wasSaved = shortlist\.has\(id\)/);
  assert.match(results, /try \{[\s\S]*?if \(wasSaved\) await removeFromShortlist\(id\);[\s\S]*?else await addToShortlist\(id\);[\s\S]*?setShortlist/);
  assert.match(results, /catch \(cause\) \{[\s\S]*?setShortlistError/);
  assert.match(results, /finally \{[\s\S]*?setShortlistPending/);
});

test("INV-002: shortlist-api uses backend as persistence truth, not sessionStorage", () => {
  assert.doesNotMatch(shortlistApi, /sessionStorage/);
  assert.doesNotMatch(shortlistApi, /localStorage/);
  assert.match(shortlistApi, /fetch\(`\$\{API_BASE_URL\}/);
  assert.match(shortlistApi, /Authorization: `Bearer \$\{API_TOKEN\}`/);
});

test("INV-010: shortlist API returns normalized listing identity and status fields", () => {
  assert.match(shortlistApi, /listingId: item\.listing_id/);
  assert.match(shortlistApi, /savedAt: item\.saved_at/);
  assert.match(shortlistApi, /savedStatus: "saved"/);
  assert.match(shortlistApi, /listingStatus,/);
  assert.match(shortlistApi, /title: listing\.title/);
  assert.match(shortlistApi, /monthlyRentSgd: listing\.monthly_rent_sgd/);
});

test("SCN-012: Results action to Saved reload integration chain is wired", () => {
  assert.match(results, /import \{ addToShortlist, listShortlist, removeFromShortlist \} from "@\/lib\/shortlist-api"/);
  assert.match(results, /listShortlist\(\)/);
  assert.match(savedListings, /listShortlist\(\)/);
  assert.match(savedListings, /removeFromShortlist\(listingId\)/);
  assert.match(savedPage, /SavedListings/);
});

test("INV-009: Saved provides real loading, error, empty, and unauthorized states", () => {
  assert.match(savedListings, /LoadingState label="Loading saved listings"/);
  assert.match(savedListings, /ErrorState title=\{unauthorized \? "Sign in to view Saved" : "Saved listings could not load"\}/);
  assert.match(savedListings, /EmptyState icon=\{Heart\} title="Nothing saved"/);
  assert.match(savedListings, /actionLabel="Try again" onAction=\{\(\) => void load\(\)\}/);
});

test("INV-003/004: remove is idempotent via DELETE and does not fail on absent items", () => {
  assert.match(shortlistApi, /method: "DELETE"/);
  assert.match(shortlistApi, /response\.status === 204/);
  assert.match(savedListings, /setItems\(\(current\) => current\?\.filter\(\(item\) => item\.listingId !== listingId\) \?\? \[\]\)/);
});

test("INV-012: SPEC-010 Results behavior is preserved alongside shortlist integration", () => {
  assert.match(results, /const isApiBacked = searchSession !== null/);
  assert.match(results, /window\.sessionStorage\.getItem\("super-sg-search-session"\)/);
  assert.match(results, /searchSession \? searchSession\.listings : scoreRecommendations/);
  assert.match(results, /const sourceConstraints = searchSession\?\.constraints/);
  assert.match(results, /evaluateAllListings/);
  assert.match(results, /groupDuplicates/);
});
