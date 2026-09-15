import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const source = readFileSync(new URL("./acquisition-api.ts", import.meta.url), "utf8");
const jobs = readFileSync(new URL("../components/admin/acquisition/acquisition-jobs.tsx", import.meta.url), "utf8");
const sources = readFileSync(new URL("../components/admin/acquisition/acquisition-sources.tsx", import.meta.url), "utf8");

test("acquisition requests are authenticated and isolated under the admin API", () => {
  assert.match(source, /Authorization: `Bearer \$\{API_TOKEN\}`/);
  assert.match(source, /\/api\/v1\/acquisition\$\{path\}/);
  assert.match(source, /response\.status === 401 \|\| response\.status === 403/);
});

test("job creation serializes a bounded immutable run request", () => {
  for (const field of ["source_id", "snapshot", "parameters", "adapter_key", "adapter_version", "parser_version", "allowed_domain", "start_url", "item_limit", "page_limit", "request_interval_ms", "executor_mode", "mode", "published_from", "published_to", "overlap_hours", "strict_publication_window", "stability_passes"]) {
    assert.match(source, new RegExp(`${field}:`));
  }
});

test("a completed job can repeat the exact immutable publication window", () => {
  assert.match(jobs, /Repeat exact window/);
  assert.match(jobs, /sourceId: job\.sourceId/);
  assert.match(jobs, /snapshot: job\.sourceSnapshot/);
  assert.match(jobs, /parameters: job\.parameters/);
});

test("source automation persists both collection cadences", () => {
  assert.match(source, /updateAcquisitionSourceSchedule/);
  assert.match(source, /incremental_interval_minutes/);
  assert.match(source, /reconciliation_interval_hours/);
});

test("99.co accepts rights-cleared files only and never enters the crawler", () => {
  assert.match(source, /import99coAuthorized/);
  assert.match(source, /acknowledge_authorized: true/);
  assert.match(source, /authorization_reference/);
  assert.match(source, /\/imports\/99co-authorized/);
  assert.match(sources, /99\.co · authorized file import/);
  assert.match(sources, /Maximum 5 MB \/ 500 listings/);
  assert.match(sources, /Contact, agent and media fields are rejected/);
  assert.match(sources, /Scheduled jobs, page crawling, image collection and contact ingestion are unavailable/);
});

test("RentInSingapore is visibly local-only and rate limited", () => {
  assert.match(source, /"rentinsingapore"/);
  assert.match(source, /"rentinsingapore\.com\.sg"/);
  assert.match(sources, /Local learning source/);
  assert.match(sources, /minimum 2-second interval/);
  assert.match(sources, /Login, user profiles, contact endpoints, APIs and premium content are never accessed/);
  assert.match(sources, /min=\{localOnly \? 2000 : 250\}/);
});

test("Hozuko is a bounded manual sitemap-only local source", () => {
  assert.match(source, /"hozuko"/);
  assert.match(source, /"www\.hozuko\.com"/);
  assert.match(source, /strictPublicationWindow: source\.adapterKey !== "hozuko"/);
  assert.match(sources, /Published sitemap only/);
  assert.match(sources, /Search, API, login, registration, profiles and contact actions are blocked/);
  assert.match(sources, /Inventory reconciliation and disappearance decisions are disabled/);
});

test("manual collection defaults to a rolling day with no page or item cap", () => {
  assert.match(source, /getTime\(\) - 24 \* 60 \* 60 \* 1000/);
  assert.match(source, /itemLimit: configuration\.itemLimit \?\? null/);
  assert.match(source, /pageLimit: configuration\.pageLimit \?\? null/);
});

test("job reads and controls use the implemented protected routes", () => {
  assert.match(source, /request\(`\/jobs\?limit=\$\{limit\}`\)/);
  assert.match(source, /request\(`\/jobs\/\$\{encodeURIComponent\(jobId\)\}`\)/);
  assert.match(source, /`\/jobs\/\$\{encodeURIComponent\(jobId\)\}\/control`/);
  assert.match(source, /JSON\.stringify\(\{ action \}\)/);
  assert.doesNotMatch(source, /\/events/);
});

test("bulk review uses bounded backend commands and revision identities", () => {
  assert.match(source, /request<ReviewDecisionResult\[]>\("\/items\/bulk-approve"/);
  assert.match(source, /request<ReviewDecisionResult\[]>\("\/items\/bulk-reject"/);
  assert.match(source, /revision_id: item\.latestRevisionId/);
  assert.match(source, /offset \+= 100/);
  assert.match(source, /items\.slice\(offset, offset \+ 100\)/);
  assert.match(source, /item_ids: batch\.map/);
});

test("draft publication supports one bounded bulk command", () => {
  assert.match(source, /request\("\/drafts\/bulk-publish"/);
  assert.match(source, /listing_ids: listingIds/);
});

test("review DTOs retain evidence, database eligibility, media, duplicate, and material-diff fields", () => {
  for (const field of ["rawBucket", "rawPath", "rawSha256", "rawByteSize", "rawContentType", "parsedPayload", "materialDiff", "duplicateHints", "reviewEligible", "databaseStatus", "captureStatus", "databaseListingId", "matchScore", "matchResolution", "matchSignals", "sourcePublishedAt", "lastSeenAt", "byteSize", "kind"]) {
    assert.match(source, new RegExp(field));
  }
});

test("review DTOs distinguish existing material updates from unchanged database records", () => {
  assert.match(source, /"update_pending"/);
  assert.match(source, /"database_update_pending"/);
});

test("review requests can include read-only first-pass availability warnings", () => {
  assert.match(source, /includeAvailabilityWarnings/);
  assert.match(source, /include_availability_warnings/);
});
