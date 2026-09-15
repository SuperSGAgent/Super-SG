import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

test("admin navigation is permission-aware and backend-protected workflow is visible", () => {
  const shell = read("../components/app-shell.tsx");
  const auth = read("admin-auth.ts");
  assert.match(auth, /listing:acquire/);
  assert.match(auth, /listing:review/);
  assert.match(shell, /\/admin\/acquisition/);
  assert.match(shell, /\/admin\/listings/);
  assert.match(shell, /\/admin\/models/);
  assert.match(shell, /\/admin\/workflows/);
  assert.match(shell, /Administrator navigation/);
  assert.match(read("../app/admin/acquisition/page.tsx"), /AdminBoundary/);
  assert.match(read("../app/admin/listings/page.tsx"), /AdminBoundary/);
  assert.match(read("../app/admin/workflows/page.tsx"), /AdminBoundary/);
  assert.match(read("../app/admin/page.tsx"), /AdminBoundary/);
});

test("administrators can inspect and cancel bounded workflow tool runs", () => {
  const page = read("../app/admin/workflows/page.tsx");
  const workflows = read("../components/admin/admin-workflows.tsx");
  const api = read("admin-workflow-api.ts");
  assert.match(page, /AdminWorkflows/);
  assert.match(workflows, /Stale results/);
  assert.match(workflows, /Revision fence/);
  assert.match(workflows, /window\.confirm/);
  assert.match(workflows, /cancelWorkflowToolRun/);
  assert.match(api, /\/tool-runs/);
  assert.match(api, /method: "POST"/);
});

test("approval and publication are two confirmed UI actions", () => {
  const review = read("../components/admin/acquisition/acquisition-review.tsx");
  const drafts = read("../components/admin/acquisition/acquisition-drafts.tsx");
  assert.match(review, /window\.confirm/);
  assert.match(review, /unpublished drafts/);
  assert.match(drafts, /publishListingDraft/);
  assert.match(drafts, /publishListingDrafts/);
  assert.match(drafts, /Select all drafts/);
  assert.match(review, /Select reviewable/);
  assert.match(review, /item\.reviewEligible/);
  assert.match(review, /Approved in database · read only/);
  assert.match(review, /Existing listing · update requires approval/);
  assert.match(review, /database_update_pending/);
  assert.match(review, /Captured before this job · awaiting approval/);
  assert.match(review, /first seen in this job/i);
  assert.match(review, /Approved in database:/);
  assert.match(review, /item\.reviewEligible && selected\.has/);
  assert.match(review, /Possibly unavailable · check 1\/2/);
  assert.match(drafts, /window\.confirm/);
});

test("jobs and review results refresh without losing tasks after navigation", () => {
  const jobs = read("../components/admin/acquisition/acquisition-jobs.tsx");
  const review = read("../components/admin/acquisition/acquisition-review.tsx");
  assert.match(jobs, /listAcquisitionJobs/);
  assert.match(jobs, /setInterval\(\(\) => void load\(\), 2000\)/);
  assert.match(jobs, /Recent jobs are restored/);
  assert.match(review, /setInterval\(\(\) => void load\(\), 3000\)/);
  assert.match(jobs, /View results/);
  assert.match(review, /jobId \? \{ jobId \}/);
  assert.match(review, /unique representative listings/);
  assert.match(review, /Unchanged database records are read-only/);
  assert.match(review, /material parser changes require explicit approval/);
  assert.match(jobs, /Media removed/);
  assert.match(jobs, /mediaFilterReasons/);
});

test("administrators can switch server-side LLM profiles without browser secrets", () => {
  const page = read("../app/admin/models/page.tsx");
  const models = read("../components/admin/admin-models.tsx");
  const profiles = read("../components/admin/acquisition/admin-llm-profiles.tsx");
  const releases = read("../components/admin/agent-release-control.tsx");
  const api = read("admin-llm-api.ts");
  assert.match(page, /AdminModels/);
  assert.match(models, /AdminLLMProfiles/);
  assert.match(profiles, /OpenAI, Grok, compatible APIs, or a local model/);
  assert.match(api, /api_key_env/);
  assert.doesNotMatch(api, /api_key:/);
  assert.match(models, /AgentReleaseControl/);
  assert.match(releases, /Create immutable draft/);
  assert.match(releases, /draft → evaluated → staged → active → retired/);
  assert.match(releases, /changing the active release affects new tasks only/);
  assert.match(api, /\/releases/);
});

test("core listing database unifies inventory and draft publication", () => {
  const page = read("../app/admin/listings/page.tsx");
  const listings = read("../components/admin/admin-listings.tsx");
  const api = read("acquisition-api.ts");
  assert.match(page, /Listing database/);
  assert.match(listings, /Draft publication/);
  assert.match(listings, /listCoreListings/);
  assert.match(listings, /published/);
  assert.match(listings, /unavailable/);
  assert.match(api, /\/listings\?/);
  assert.match(listings, /Save new version/);
  assert.match(listings, /Delete permanently/);
  assert.match(listings, /type the listing ID/i);
  assert.match(api, /updateCoreListing/);
  assert.match(api, /deleteCoreListing/);
  assert.match(api, /method: "PATCH"/);
  assert.match(api, /method: "DELETE"/);
  assert.match(listings, /Admin activity/);
  assert.match(api, /listListingAdminAudit/);
});

test("review and canonical inventory expose matching-ready source details", () => {
  const review = read("../components/admin/acquisition/acquisition-review.tsx");
  const listings = read("../components/admin/admin-listings.tsx");
  assert.match(review, /Matching-ready source details/);
  assert.match(review, /tenantRequirementCodes/);
  assert.match(listings, /Source details/);
  assert.match(listings, /normalizationMetadata/);
});
