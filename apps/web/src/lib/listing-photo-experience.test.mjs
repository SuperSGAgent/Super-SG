import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const review = readFileSync(new URL("../components/admin/acquisition/acquisition-review.tsx", import.meta.url), "utf8");
const browse = readFileSync(new URL("../components/browse-listings.tsx", import.meta.url), "utf8");
const search = readFileSync(new URL("./search-api.ts", import.meta.url), "utf8");

test("review cards show signed staged photos without click-to-enlarge links", () => {
  assert.match(review, /ReviewPreview item=\{item\}/);
  assert.match(review, /ProtectedMedia admin kind="staged" id=\{media\.id\}/);
  assert.doesNotMatch(review, /href=\{media\.previewUrl/);
  assert.doesNotMatch(review, /Open listing image/);
});

test("listing database groups inventory with dynamic source tabs", () => {
  const admin = readFileSync(new URL("../components/admin/admin-listings.tsx", import.meta.url), "utf8");
  assert.match(admin, /listListingSources/);
  assert.match(admin, /aria-label="Listing sources"/);
  assert.match(admin, /source\.listingCount/);
});

test("browse listings open an in-app detail gallery with full listing copy", () => {
  assert.match(browse, /ListingDetails listing=\{selectedListing\}/);
  assert.match(browse, /查看详情和照片/);
  assert.match(browse, /listing\.description/);
  assert.match(search, /description: listing\.description/);
});
