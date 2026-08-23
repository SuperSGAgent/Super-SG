import assert from "node:assert/strict";
import test from "node:test";
import { renderFrameworkPr, renderSpecPr } from "../orchestrator/pr-description.mjs";

const frameworkInput = {
  why: ["Repeated BUILD retries lacked persisted repair context."],
  whatChanged: ["Added one reusable prompt-context formatter.", "Kept lifecycle and approval behavior unchanged."],
  validation: ["Framework tests: 47/47 PASS", "GitHub CI: framework / backend / frontend / security PASS"],
  providerCalls: { codex: 0, qwen: 0, grok: 0 },
  scope: ["Framework runner and deterministic tests only."],
  applicationOrSpecImplementationTouched: false,
  status: "READY FOR HUMAN REVIEW",
};

test("Framework PR description uses the exact concise standard sections", () => {
  const rendered = renderFrameworkPr(frameworkInput);
  assert.equal(rendered, `## Why

- Repeated BUILD retries lacked persisted repair context.

## What Changed

- Added one reusable prompt-context formatter.
- Kept lifecycle and approval behavior unchanged.

## Validation

- Framework tests: 47/47 PASS
- GitHub CI: framework / backend / frontend / security PASS
- Provider calls: Codex 0 / Qwen 0 / Grok 0

## Scope

- Framework runner and deterministic tests only.
- Application/SPEC implementation touched: NO

## Status

- **READY FOR HUMAN REVIEW**`);
  assert.deepEqual([...rendered.matchAll(/^## .+$/gm)].map((match) => match[0]), ["## Why", "## What Changed", "## Validation", "## Scope", "## Status"]);
  assert.equal((rendered.match(/Provider calls:/g) ?? []).length, 1);
});

test("SPEC PR description uses exact sections, visible non-goals, and one blocker", () => {
  const rendered = renderSpecPr({
    objective: ["Expose deterministic screening for one canonical listing snapshot."],
    whatChanged: ["Added a versioned authenticated endpoint."],
    contractCoverage: ["15/15 invariants and 15/15 scenarios covered.", "Candidate SHA: abc123; review evidence: audit://review/1"],
    validation: ["Backend: 83/83 PASS", "CI: backend FAIL; other required checks PASS"],
    providerCalls: { codex: 2, qwen: 0, grok: 0 },
    scopeNonGoals: ["No ranking, comparison, recommendation, or persistence."],
    status: "BLOCKED",
    blocker: "Backend Ruff gate reports three unused imports.",
  });
  assert.deepEqual([...rendered.matchAll(/^## .+$/gm)].map((match) => match[0]), ["## Objective", "## What Changed", "## Contract Coverage", "## Validation", "## Scope / Non-Goals", "## Status"]);
  assert.match(rendered, /- No ranking, comparison, recommendation, or persistence\./);
  assert.match(rendered, /- \*\*BLOCKED\*\*\n- Blocker: Backend Ruff gate reports three unused imports\./);
  assert.equal((rendered.match(/Provider calls:/g) ?? []).length, 1);
  assert.equal((rendered.match(/BLOCKED/g) ?? []).length, 1);
});

test("PR formatter rejects misplaced provider counts, invalid status, and verbose bullets", () => {
  assert.throws(() => renderFrameworkPr({ ...frameworkInput, why: ["Provider calls: 0"] }), /only under Validation/);
  assert.throws(() => renderFrameworkPr({ ...frameworkInput, status: "OPEN" }), /Unsupported PR status/);
  assert.throws(() => renderFrameworkPr({ ...frameworkInput, why: ["x".repeat(301)] }), /must be concise/);
  assert.throws(() => renderFrameworkPr({ ...frameworkInput, why: ["line one\nraw pipeline line two"] }), /not raw multiline output/);
  assert.throws(() => renderFrameworkPr({ ...frameworkInput, why: ["This is READY FOR HUMAN REVIEW"] }), /only under Status/);
  assert.throws(() => renderSpecPr({
    objective: ["One result."], whatChanged: ["One change."], contractCoverage: ["Covered."], validation: ["PASS"], scopeNonGoals: ["No batch."], status: "BLOCKED",
  }), /blocker must not be empty/);
});
