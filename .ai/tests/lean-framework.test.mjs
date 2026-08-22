import assert from "node:assert/strict";
import test from "node:test";
import { completeFromHumanMerge, contractDelta, contractManifest, createLeanState, evidenceKey, freezeContract, providerPreflight, readyForHumanReview, recordCleanup, recordProviderCall, reusableEvidence, reviewScope, routeReviewer, transitionLean } from "../orchestrator/lean-framework.mjs";

const spec = `# Objective\nShip one thing.\n## Scope\nIncluded.\n## Invariants\n### INV-001 Identity\nStable.\n## Scenarios\n### SCN-001 Create\nWorks.\n## Out of Scope\nNo UI.\n`;
const validation = contractManifest(spec, "# Plan\nPlan", "version: 0.2.0");

test("qualification: lifecycle has only four states and repair loop", () => {
  let state = createLeanState("SPEC-999", "a");
  assert.equal(state.lifecycle, "PLANNING");
  state = freezeContract(state, validation, { actor: "human", authority: "Product Owner" });
  assert.equal(state.lifecycle, "BUILDING");
  state = transitionLean(state, "REVIEW");
  state = transitionLean(state, "BUILDING");
  assert.equal(state.lifecycle, "BUILDING");
  assert.throws(() => transitionLean(state, "DONE"), /Invalid Lean/);
});

test("qualification: contract completeness, traceability, and freeze evidence", () => {
  assert.equal(validation.ok, true);
  assert.deepEqual(reviewScope({ manifest: validation.manifest }), { invariants: ["INV-001"], scenarios: ["SCN-001"] });
  const invalid = contractManifest("# Objective\nNo contract", "plan", "tasks");
  assert.equal(invalid.ok, false);
  assert.match(invalid.errors.join(" "), /INV-NNN/);
  const frozen = freezeContract(createLeanState("SPEC-999"), validation, { actor: "rookie", authority: "Product Owner", timestamp: "2026-08-22T00:00:00Z" });
  assert.equal(frozen.contract_freeze.actor, "rookie");
  assert.equal(frozen.semantic_input_digest, validation.semantic_input_digest);
});

test("qualification: architect semantic drift is rejected outside approved delta", () => {
  const current = { ...validation.manifest, invariants: ["INV-001", "INV-002"] };
  assert.equal(contractDelta(validation.manifest, current).allowed, false);
  assert.equal(contractDelta(validation.manifest, current, ["invariants"]).allowed, true);
});

test("qualification: preflight blocks before billable dispatch", () => {
  const failed = providerPreflight({ route: "qwen", authenticated: true, budgetRemaining: 1, worktreeReady: true, dependenciesReady: true, servicesReady: false });
  assert.equal(failed.ok, false);
  assert.equal(failed.dispatch, false);
  const reused = providerPreflight({ reusable: true });
  assert.equal(reused.ok, true);
  assert.equal(reused.dispatch, false);
});

test("qualification: exact evidence binding reuses unchanged input only", () => {
  const binding = { head_sha: "abc", semantic_input_digest: "semantic", config_digest: "config" };
  const evidence = { key: evidenceKey(binding), result: "PASS" };
  assert.equal(reusableEvidence(evidence, binding), true);
  assert.equal(reusableEvidence(evidence, { ...binding, head_sha: "def" }), false);
});

test("qualification: Qwen is default and Grok is escalation only", () => {
  assert.equal(routeReviewer(), "qwen");
  assert.equal(routeReviewer({ qwenResult: "NEEDS_ARCHITECTURE_DECISION" }), "grok");
  assert.equal(routeReviewer({ humanRequested: true }), "grok");
});

test("qualification: provider ledger is append-only and minimal", () => {
  const initial = createLeanState("SPEC-999");
  const next = recordProviderCall(initial, { spec_id: "SPEC-999", task: "REVIEW-001", role: "reviewer", provider: "qwen", purpose: "independent review", attempt: 0, semantic_input_hash: "hash", billable_dispatch: true, transport: "PASS", parse: "PASS", accepted_result: "PASS" });
  assert.equal(initial.provider_calls.length, 0);
  assert.equal(next.provider_calls.length, 1);
  assert.equal("raw_response" in next.provider_calls[0], false);
});

test("qualification: Human merge is sole final authority and cleanup cannot block DONE", () => {
  let state = freezeContract(createLeanState("SPEC-999"), validation, { actor: "human", authority: "Product Owner" });
  state = transitionLean(state, "REVIEW");
  const ci = { result: "PASS", head_sha: "head" };
  state = readyForHumanReview(state, { pr: { number: 9, url: "https://example.invalid/9" }, head_sha: "head", ci, independent_review: { result: "PASS", head_sha: "head" }, material_changes: ["framework"], known_risks: [] });
  assert.equal(state.lifecycle, "REVIEW");
  assert.equal(state.gate, "READY_FOR_HUMAN_REVIEW");
  assert.throws(() => completeFromHumanMerge(state, { pr: { number: 9, merged: false }, approved_head_sha: "head", merge_sha: "merge", ci, originMainContainsMerge: true }), /DONE requires/);
  state = completeFromHumanMerge(state, { pr: { number: 9, merged: true }, approved_head_sha: "head", merge_sha: "merge", ci, originMainContainsMerge: true, actor: "human", merged_at: "now" });
  assert.equal(state.lifecycle, "DONE");
  state = recordCleanup(state, { ok: false, warning: "branch retained" });
  assert.equal(state.lifecycle, "DONE");
});
