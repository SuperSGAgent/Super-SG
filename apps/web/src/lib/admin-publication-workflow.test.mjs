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
  assert.match(read("../app/admin/acquisition/page.tsx"), /AdminBoundary/);
});

test("approval and publication are two confirmed UI actions", () => {
  const review = read("../components/admin/acquisition/acquisition-review.tsx");
  const drafts = read("../components/admin/acquisition/acquisition-drafts.tsx");
  assert.match(review, /window\.confirm/);
  assert.match(review, /unpublished drafts/);
  assert.match(drafts, /publishListingDraft/);
  assert.match(drafts, /publishListingDrafts/);
  assert.match(drafts, /Select all drafts/);
  assert.match(review, /Select all/);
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
  assert.match(review, /including unchanged or already approved records/);
  assert.match(jobs, /Media removed/);
  assert.match(jobs, /mediaFilterReasons/);
});

test("administrators can switch server-side LLM profiles without browser secrets", () => {
  const workspace = read("../components/admin/acquisition/acquisition-workspace.tsx");
  const profiles = read("../components/admin/acquisition/admin-llm-profiles.tsx");
  const api = read("admin-llm-api.ts");
  assert.match(workspace, /AI models/);
  assert.match(profiles, /OpenAI, Grok, compatible APIs, or a local model/);
  assert.match(api, /api_key_env/);
  assert.doesNotMatch(api, /api_key:/);
});
