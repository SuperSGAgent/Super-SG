import assert from "node:assert/strict";
import test from "node:test";
import { executionAccounting, oldCandidateRegressionSnapshot, requireRedRegressionGate, substantiveRegressionIds, substantiveRegressionGate } from "../orchestrator/regression-gates.mjs";

const oldCandidate = "9af15a956e84842aee98dbee5805e5831240042f";
const repoRoot = new URL("../..", import.meta.url).pathname;

test("SPEC-009 old frozen candidate is deterministically RED for substantive review defects", () => {
  const gate = oldCandidateRegressionSnapshot(repoRoot, oldCandidate);
  assert.equal(gate.status, "RED");
  assert.equal(gate.candidate_sha, oldCandidate);
  assert.deepEqual(gate.required, substantiveRegressionIds);
  assert.deepEqual(gate.missing, []);
  assert.doesNotThrow(() => requireRedRegressionGate(gate, oldCandidate));
});

test("semantic repair gate cannot open without RED evidence for every defect", () => {
  const gate = substantiveRegressionGate({ candidateSha: oldCandidate, results: { "INV-007": "RED" } });
  assert.equal(gate.status, "BLOCKED");
  assert.throws(() => requireRedRegressionGate(gate, oldCandidate), /RED regression gate/);
});

test("runtime failures and semantic repair cycles use separate counters", () => {
  assert.deepEqual(executionAccounting([
    { provider_attempt: true, runtime_recovery: true },
    { provider_attempt: true, runtime_recovery: true },
    { provider_attempt: true, semantic_repair_cycle: true },
  ]), { provider_attempts: 3, runtime_recoveries: 2, semantic_repair_cycles: 1 });
});
