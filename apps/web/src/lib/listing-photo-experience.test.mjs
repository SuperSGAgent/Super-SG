import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const review = readFileSync(new URL("../components/admin/acquisition/acquisition-review.tsx", import.meta.url), "utf8");
const browse = readFileSync(new URL("../components/browse-listings.tsx", import.meta.url), "utf8");
const search = readFileSync(new URL("./search-api.ts", import.meta.url), "utf8");

test("review cards show signed staged photos before opening evidence", () => {
  assert.match(review, /ReviewPreview item=\{item\}/);
  assert.match(review, /media\.previewUrl/);
  assert.match(review, /Open listing image/);
});

test("browse listings open an in-app detail gallery with full listing copy", () => {
  assert.match(browse, /ListingDetails listing=\{selectedListing\}/);
  assert.match(browse, /查看详情和照片/);
  assert.match(browse, /listing\.description/);
  assert.match(search, /description: listing\.description/);
});
