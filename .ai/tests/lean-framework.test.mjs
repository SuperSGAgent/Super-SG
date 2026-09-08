import assert from "node:assert/strict";
import test from "node:test";
import { execFileSync } from "node:child_process";
import { chmodSync, closeSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, unlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import YAML from "yaml";
import { loadFeatureDocument, leanResumePlan, validateLeanBuildingDocument } from "../orchestrator/devctl.mjs";
import { parseIndependentReview } from "../orchestrator/adapters.mjs";
import { boundedEvidenceText, completeFromHumanMerge, contractDelta, contractManifest, createLeanState, evidenceKey, freezeContract, providerAttemptCount, providerPreflight, readyForHumanReview, readyForMergeEvidence, recordCleanup, recordHumanApprovalEvidence, recordProviderCall, reusableEvidence, reviewScope, routeReviewer, transitionLean, verifyExactCandidateMerge, verifyFinalCandidate } from "../orchestrator/lean-framework.mjs";
import { appendEvidence, candidateEvidence, createReviewEvidencePackage, freezeCandidate, historicalReviewRetryEligibility, persistReviewerRawResponse, prepareReviewEvidenceTransport, recordCandidateCi, recordCandidateDone, recordCandidateHumanApproval, recordCandidateReadyForMerge, recordCandidateSuccessor, verifyCandidateStatus } from "../orchestrator/lean-evidence.mjs";
import { acceptedReviewForCandidate, acquireRunnerLock, assertIndependentReviewer, buildRepairContext, inspectRunnerLock, persistedFailureFallbackEligibility, postDispatchFallbackEligibility, reconcileReviewerSubstitutionEvidence, resolveReviewerForCandidate, reviewAttemptLimit, reviewerProviderForTask, routedProviderCandidates, runLeanPipeline, taskPrompt } from "../orchestrator/lean-runner.mjs";
import { candidateCheckPlan, qualificationKey, protocolRetryAllowed, readQualificationAttestation, reusableQualification, runParallelChecks, writeQualificationAttestation } from "../orchestrator/throughput.mjs";
import { collectPreflightBlockers } from "../orchestrator/preflight.mjs";

const spec = `# Objective\nShip one thing.\n## Scope\nIncluded.\n## Invariants\n### INV-001 Identity\nStable.\n## Scenarios\n### SCN-001 Create\nWorks.\n## Out of Scope\nNo UI.\n`;
const validation = contractManifest(spec, "# Plan\nPlan", "version: 0.2.0");

function temporaryGitRepo() {
  const root = mkdtempSync(join(tmpdir(), "reviewer-raw-evidence-"));
  execFileSync("git", ["init", "-q"], { cwd: root });
  execFileSync("git", ["config", "user.email", "test@example.com"], { cwd: root });
  execFileSync("git", ["config", "user.name", "Framework Test"], { cwd: root });
  writeFileSync(join(root, "README.md"), "test\n");
  execFileSync("git", ["add", "README.md"], { cwd: root });
  execFileSync("git", ["commit", "-qm", "test"], { cwd: root });
  return root;
}

test("qualification: reviewer raw response is persisted before schema parsing", () => {
  const root = temporaryGitRepo();
  const raw = JSON.stringify({ result: "PASS", summary: "verified", blocking_findings: [], optional_suggestions: [] });
  const evidence = persistReviewerRawResponse(root, { specId: "SPEC-999", task: "REVIEW-001", provider: "grok", model: "test-model", invocationId: "inv-1", candidateSha: "candidate", packageDigest: "package", rawResponse: raw });
  assert.equal(readFileSync(evidence.raw_response_path, "utf8"), raw);
  assert.equal(parseIndependentReview(readFileSync(evidence.raw_response_path, "utf8"), "grok").result, "PASS");
  assert.equal(JSON.parse(readFileSync(evidence.metadata_path, "utf8")).candidate_sha, "candidate");
  assert.equal(statSync(evidence.raw_response_path).mode & 0o222, 0);
  rmSync(root, { recursive: true, force: true });
});

test("qualification: malformed reviewer JSON is retained for deterministic recovery", () => {
  const root = temporaryGitRepo();
  const raw = "not-json-from-provider";
  const evidence = persistReviewerRawResponse(root, { specId: "SPEC-999", task: "REVIEW-001", provider: "grok", candidateSha: "candidate", packageDigest: "package", rawResponse: raw });
  assert.equal(readFileSync(evidence.raw_response_path, "utf8"), raw);
  assert.throws(() => parseIndependentReview(raw, "grok"), /not valid JSON/);
  rmSync(root, { recursive: true, force: true });
});

test("qualification: empty reviewer response is a transport failure", () => {
  const root = temporaryGitRepo();
  assert.throws(() => persistReviewerRawResponse(root, { specId: "SPEC-999", task: "REVIEW-001", provider: "grok", candidateSha: "candidate", packageDigest: "package", rawResponse: "" }), /REVIEW_TRANSPORT_FAILURE/);
  rmSync(root, { recursive: true, force: true });
});

test("qualification: provider failures persist as bounded digest-bearing state evidence", () => {
  const raw = `provider failed\n${"large raw prompt and output\n".repeat(1000)}usage limit`;
  const bounded = boundedEvidenceText(raw, 1024);
  assert.ok(Buffer.byteLength(bounded, "utf8") <= 1024);
  assert.match(bounded, /^provider failed/);
  assert.match(bounded, /original_bytes=/);
  assert.match(bounded, /sha256=[a-f0-9]{64}/);
  assert.match(bounded, /usage limit$/);
  assert.equal(boundedEvidenceText("small failure", 1024), "small failure");
});

test("qualification: raw evidence binds candidate, package digest, and invocation metadata", () => {
  const root = temporaryGitRepo();
  const evidence = persistReviewerRawResponse(root, { specId: "SPEC-999", task: "REVIEW-001", provider: "grok", model: "grok-test", invocationId: "inv-42", timestamp: "2026-08-24T00:00:00.000Z", candidateSha: "candidate-sha", packageDigest: "package-digest", rawResponse: "{}" });
  const metadata = JSON.parse(readFileSync(evidence.metadata_path, "utf8"));
  assert.deepEqual({ provider: metadata.provider, model: metadata.model, invocation_id: metadata.invocation_id, timestamp: metadata.timestamp, candidate_sha: metadata.candidate_sha, evidence_package_digest: metadata.evidence_package_digest }, { provider: "grok", model: "grok-test", invocation_id: "inv-42", timestamp: "2026-08-24T00:00:00.000Z", candidate_sha: "candidate-sha", evidence_package_digest: "package-digest" });
  rmSync(root, { recursive: true, force: true });
});

test("qualification: credentials are never persisted as reviewer raw evidence", () => {
  const root = temporaryGitRepo();
  assert.throws(() => persistReviewerRawResponse(root, { specId: "SPEC-999", task: "REVIEW-001", provider: "grok", candidateSha: "candidate", packageDigest: "package", rawResponse: "Authorization: Bearer secret-token" }), /credentials/);
  rmSync(root, { recursive: true, force: true });
});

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

test("qualification: unified preflight aggregates all known blockers", () => {
  const result = collectPreflightBlockers({
    requiredFrameworkCommits: ["framework-sha"],
    mergedFrameworkCommits: [],
    frameworkBinding: { version: "0.3.13" },
    expectedBinding: { version: "0.3.17", digest: "expected" },
    runtimeQualification: { runtime_qualification_result: "FAIL" },
    route: null,
    authenticated: false,
    budgetRemaining: 0,
    worktreeReady: false,
    dependenciesReady: false,
    servicesReady: false,
    task: { id: "BUILD-002", scope: { allowed: [], forbidden: [] } },
    targetPaths: ["/missing/target.tsx"],
    validationCommands: ["eslint"],
    availableCommands: [],
    candidateIntegrationReady: false,
    humanApprovals: { contract_freeze: false },
  });
  assert.equal(result.ok, false);
  assert.ok(result.blockers.length >= 12);
  for (const code of ["FRAMEWORK_NOT_MERGED", "FRAMEWORK_BINDING_MISMATCH", "RUNTIME_NOT_QUALIFIED", "ROUTE_MISSING", "PROVIDER_AUTH_UNAVAILABLE", "PROVIDER_BUDGET_EXHAUSTED", "WORKTREE_UNAVAILABLE", "DEPENDENCIES_UNAVAILABLE", "SERVICES_UNAVAILABLE", "SCOPE_EMPTY", "TARGET_MISSING", "VALIDATION_COMMAND_UNAVAILABLE", "CANDIDATE_INTEGRATION_UNAVAILABLE", "HUMAN_APPROVAL_MISSING"]) {
    assert.ok(result.blockers.some((blocker) => blocker.code === code), `missing blocker ${code}`);
  }
});

test("qualification: preflight allows an explicit target despite a broad forbidden pattern", () => {
  const task = { id: "FRAMEWORK-REPAIR", scope: { allowed: [".ai/orchestrator/policy.mjs"], forbidden: ["**/*"] } };
  const result = collectPreflightBlockers({
    runtimeQualification: { runtime_qualification_result: "PASS" },
    route: "codex",
    authenticated: true,
    budgetRemaining: 1,
    worktreeReady: true,
    dependenciesReady: true,
    servicesReady: true,
    task,
    targetPaths: [".ai/orchestrator/policy.mjs"],
    scopePaths: [".ai/orchestrator/policy.mjs"],
    repoRoot: process.cwd(),
    candidateIntegrationReady: true,
  });
  assert.equal(result.ok, true);
  assert.equal(result.blockers.length, 0);

  const rejected = collectPreflightBlockers({
    runtimeQualification: { runtime_qualification_result: "PASS" },
    route: "codex",
    authenticated: true,
    budgetRemaining: 1,
    worktreeReady: true,
    dependenciesReady: true,
    servicesReady: true,
    task,
    targetPaths: ["apps/web/src/components/saved/other.tsx"],
    scopePaths: ["apps/web/src/components/saved/other.tsx"],
    repoRoot: process.cwd(),
    candidateIntegrationReady: true,
  });
  assert.ok(rejected.blockers.some((blocker) => blocker.code === "SCOPE_CONFLICT"));
});

test("qualification: runner lock distinguishes live and stale owners", () => {
  const root = mkdtempSync(join(tmpdir(), "lean-runner-lock-"));
  const lock = join(root, "runner.lock");
  try {
    writeFileSync(lock, JSON.stringify({ pid: process.pid, feature_id: "SPEC-999" }));
    assert.equal(inspectRunnerLock(lock).live, true);
    writeFileSync(lock, JSON.stringify({ pid: 999999, feature_id: "SPEC-999" }));
    const stale = inspectRunnerLock(lock);
    assert.equal(stale.exists, true);
    assert.equal(stale.live, false);
    assert.equal(stale.metadata.feature_id, "SPEC-999");
  } finally { rmSync(root, { recursive: true, force: true }); }
});

test("qualification: explicit orphan recovery preserves lock and pending-dispatch evidence", () => {
  const root = mkdtempSync(join(tmpdir(), "lean-runner-recovery-"));
  const lock = join(root, "runner.lock");
  try {
    writeFileSync(lock, JSON.stringify({ pid: 999999, feature_id: "SPEC-999", acquired_at: "yesterday" }));
    let persisted;
    const state = { provider_calls: [{ task: "BUILD-001", provider: "qwen", billable_dispatch: true, accepted_result: "PENDING", attempt: 0 }], events: [] };
    const acquired = acquireRunnerLock(lock, "SPEC-999", { recoverOrphan: true, state, persist: (next) => { persisted = next; } });
    assert.equal(acquired.recovered, true);
    assert.equal(inspectRunnerLock(lock).metadata.feature_id, "SPEC-999");
    assert.equal(persisted.events.at(-1).type, "STALE_RUNNER_LOCK_RECOVERED");
    assert.deepEqual(persisted.events.at(-1).pending_dispatches, [{ task: "BUILD-001", provider: "qwen", attempt: 0 }]);
    closeSync(acquired.lock);
    unlinkSync(lock);
  } finally { rmSync(root, { recursive: true, force: true }); }
});

test("qualification: exact evidence binding reuses unchanged input only", () => {
  const binding = { head_sha: "abc", semantic_input_digest: "semantic", config_digest: "config" };
  const evidence = { key: evidenceKey(binding), result: "PASS" };
  assert.equal(reusableEvidence(evidence, binding), true);
  assert.equal(reusableEvidence(evidence, { ...binding, head_sha: "def" }), false);
});

test("qualification: accepted review reuse is bound to the exact candidate SHA", () => {
  const records = [
    { type: "INDEPENDENT_REVIEW", candidate_sha: "candidate-a", payload: { task: "REVIEW-001", result: "PASS", head_sha: "candidate-a" } },
  ];
  assert.equal(acceptedReviewForCandidate(records, "REVIEW-001", "candidate-a"), records[0]);
  assert.equal(acceptedReviewForCandidate(records, "REVIEW-001", "candidate-b"), null);
  assert.equal(acceptedReviewForCandidate(records, "REVIEW-002", "candidate-a"), null);
});

test("qualification: one authorized evidence-only review retry gets exactly one extra attempt", () => {
  assert.equal(reviewAttemptLimit(4, false), 4);
  assert.equal(reviewAttemptLimit(4, true), 5);
  assert.throws(() => reviewAttemptLimit(0, true), /positive integer/);
});

test("qualification: Grok is the normal independent reviewer and Qwen is escalation-only", () => {
  assert.equal(routeReviewer(), "grok");
  assert.equal(reviewerProviderForTask({ risk: "R2" }, { role_router: { reviewer: { primary: "grok" }, escalation_reviewer: { primary: "qwen" } } }, {}), "grok");
  assert.equal(reviewerProviderForTask({ risk: "R3" }, { role_router: { reviewer: { primary: "codex" }, escalation_reviewer: { primary: "qwen" } } }, {}), "qwen");
});

test("qualification: Qwen fallback implementer resolves the independent reviewer to Grok", () => {
  const task = { role: { primary: "reviewer" }, risk: "R2" };
  const models = { role_router: { reviewer: { primary: "grok" }, escalation_reviewer: { primary: "qwen" } } };
  const config = { default_independent_reviewer: "grok", escalation_reviewer: "qwen" };
  const normal = resolveReviewerForCandidate(task, models, config, { provider_calls: [] });
  assert.equal(normal.provider, "grok");
  assert.equal(normal.substitution, null);
  const substituted = resolveReviewerForCandidate(task, models, config, { provider_calls: [{ role: "frontend", provider: "qwen", billable_dispatch: true }] });
  assert.equal(substituted.provider, "grok");
  assert.deepEqual(substituted.substitution, null);
});

test("qualification: reviewer substitution is written once before candidate freeze", () => {
  const state = { events: [] };
  const substitution = { original_reviewer: "codex", actual_implementer: "codex", substitution_reason: "bounded fallback conflict", resolved_reviewer: "grok" };
  const result = reconcileReviewerSubstitutionEvidence(state, "REVIEW-001", substitution);
  assert.equal(result.changed, true);
  assert.equal(result.reused, false);
  assert.equal(result.state.events.length, 1);
  assert.deepEqual(
    Object.fromEntries(Object.keys(substitution).map((field) => [field, result.state.events[0][field]])),
    substitution,
  );
  assert.equal(result.state.events[0].type, "REVIEWER_ROUTE_SUBSTITUTED");
  assert.equal(result.state.events[0].task, "REVIEW-001");
});

test("qualification: frozen resume reuses identical reviewer substitution without tracked mutation", () => {
  const root = mkdtempSync(join(tmpdir(), "lean-reviewer-resume-"));
  const substitution = { original_reviewer: "codex", actual_implementer: "codex", substitution_reason: "bounded fallback conflict", resolved_reviewer: "grok" };
  const state = { events: [{ type: "REVIEWER_ROUTE_SUBSTITUTED", task: "REVIEW-001", ...substitution }] };
  try {
    execFileSync("git", ["init", "-q"], { cwd: root });
    execFileSync("git", ["config", "user.email", "test@example.com"], { cwd: root });
    execFileSync("git", ["config", "user.name", "Test"], { cwd: root });
    writeFileSync(join(root, "candidate.txt"), "immutable\n");
    execFileSync("git", ["add", "candidate.txt"], { cwd: root });
    execFileSync("git", ["commit", "-qm", "candidate"], { cwd: root });
    const beforeSha = execFileSync("git", ["rev-parse", "HEAD"], { cwd: root, encoding: "utf8" }).trim();
    const beforeState = JSON.stringify(state);
    const result = reconcileReviewerSubstitutionEvidence(state, "REVIEW-001", substitution, { candidateFrozen: true });
    assert.equal(result.changed, false);
    assert.equal(result.reused, true);
    assert.equal(JSON.stringify(result.state), beforeState);
    assert.equal(execFileSync("git", ["status", "--porcelain"], { cwd: root, encoding: "utf8" }), "");
    assert.equal(execFileSync("git", ["rev-parse", "HEAD"], { cwd: root, encoding: "utf8" }).trim(), beforeSha);
  } finally { rmSync(root, { recursive: true, force: true }); }
});

test("qualification: frozen resume reuses identical ledger substitution and rejects conflicts", () => {
  const substitution = { original_reviewer: "codex", actual_implementer: "codex", substitution_reason: "bounded fallback conflict", resolved_reviewer: "grok" };
  const ledgerRecords = [{ type: "PROVIDER_CALL", payload: { task: "REVIEW-001", reviewer_substitution: substitution } }];
  const reused = reconcileReviewerSubstitutionEvidence({ events: [] }, "REVIEW-001", substitution, { candidateFrozen: true, ledgerRecords });
  assert.equal(reused.reused, true);
  assert.equal(reused.changed, false);
  assert.throws(
    () => reconcileReviewerSubstitutionEvidence({ events: [{ type: "REVIEWER_ROUTE_SUBSTITUTED", task: "REVIEW-001", ...substitution, resolved_reviewer: "codex" }] }, "REVIEW-001", substitution, { candidateFrozen: true }),
    /conflicts with resolved route/,
  );
  assert.throws(
    () => reconcileReviewerSubstitutionEvidence({ events: [] }, "REVIEW-001", substitution, { candidateFrozen: true }),
    /tracked backfill is forbidden/,
  );
});

test("qualification: Codex BUILD route has bounded Qwen fallback", () => {
  assert.deepEqual(routedProviderCandidates({ role: { primary: "backend" } }, { role_router: { backend: { primary: "codex", fallback: "qwen" } } }, {}), ["codex", "qwen"]);
  assert.deepEqual(routedProviderCandidates({ role: { primary: "reviewer" }, risk: "R2" }, { role_router: { reviewer: { primary: "grok" }, escalation_reviewer: { primary: "qwen" } } }, {}), ["grok"]);
});

test("qualification: BUILD-002 prompt uses authoritative frontend file map and bounded policy", () => {
  const root = temporaryGitRepo();
  try {
    mkdirSync(join(root, "specs"), { recursive: true });
    writeFileSync(join(root, "spec.md"), spec);
    writeFileSync(join(root, "plan.md"), "# Plan\nPlan\n");
    const task = {
      id: "BUILD-002",
      title: "Integrate frontend",
      role: { primary: "frontend" },
      scope: { allowed: ["apps/web/src/**"], generated: [], forbidden: ["backend/**"] },
    };
    const state = {
      semantic_input_digest: "digest",
      contract_freeze: { manifest: { invariants: ["INV-001"], scenarios: ["SCN-001"] } },
    };
    const prompt = taskPrompt(task, { document: { feature: { spec: "spec.md", plan: "plan.md" } } }, state, root);
    assert.match(prompt, /FOCUSED BUILD-002 EXECUTION POLICY/);
    assert.match(prompt, /listing-results\.tsx/);
    assert.match(prompt, /app\/saved\/page\.tsx/);
    assert.match(prompt, /search-api\.ts/);
    assert.match(prompt, /listing-types\.ts/);
    assert.match(prompt, /Do not use broad repository scans/);
    assert.match(prompt, /Do not re-list unchanged directories/);
    assert.match(prompt, /Move to implementation/);
    assert.match(prompt, /BUILD-002-relevant frontend tests/);
    assert.match(prompt, /Stop immediately/);
  } finally { rmSync(root, { recursive: true, force: true }); }
});

test("qualification: post-dispatch fallback requires persisted failure, clean worktree, and explicit Human authorization", () => {
  const task = { role: { primary: "frontend" } };
  const eligible = postDispatchFallbackEligibility({ task, primary: "qwen", fallback: "codex", providerSessionTerminated: true, candidatePresent: false, worktreeDiff: false, failureEvidencePersisted: true, humanAuthorization: { approved: true, actor: "rookie", reason: "Qwen runtime failure" } });
  assert.deepEqual(eligible, { eligible: true, failures: [] });
  assert.equal(postDispatchFallbackEligibility({ ...task, primary: "qwen", fallback: "codex", providerSessionTerminated: true, failureEvidencePersisted: true, humanAuthorization: { approved: false } }).eligible, false);
  assert.equal(postDispatchFallbackEligibility({ ...task, primary: "qwen", fallback: "codex", providerSessionTerminated: true, worktreeDiff: true, failureEvidencePersisted: true, humanAuthorization: { approved: true, actor: "rookie", reason: "retry" } }).eligible, false);
  assert.equal(postDispatchFallbackEligibility({ task: { role: { primary: "reviewer" } }, primary: "qwen", fallback: "codex", providerSessionTerminated: true, failureEvidencePersisted: true, humanAuthorization: { approved: true, actor: "rookie", reason: "invalid" } }).eligible, false);
});

test("qualification: persisted primary failure authorizes one bounded fallback without redispatching primary", () => {
  const state = { provider_calls: [{ task: "BUILD-001", provider: "qwen", billable_dispatch: true }], events: [{ type: "PIPELINE_EXECUTION_BLOCKED" }] };
  const models = { role_router: { frontend: { primary: "qwen", fallback: "codex" } } };
  const authorization = { approved: true, actor: "Human", reason: "terminated primary without candidate", recovery: { primary_terminated: true, no_live_session: true, no_candidate: true, worktree_safe: true } };
  const decision = persistedFailureFallbackEligibility({ state, task: { id: "BUILD-001", role: { primary: "frontend" } }, models, humanAuthorization: authorization });
  assert.equal(decision.eligible, true);
  assert.equal(decision.primary, "qwen");
  assert.equal(decision.fallback, "codex");
  assert.equal(persistedFailureFallbackEligibility({ state, task: { id: "BUILD-001", role: { primary: "frontend" } }, models, humanAuthorization: { ...authorization, recovery: { ...authorization.recovery, no_live_session: false } } }).eligible, false);
  assert.equal(persistedFailureFallbackEligibility({ state: { ...state, provider_calls: [...state.provider_calls, { task: "BUILD-001", provider: "codex", billable_dispatch: true }] }, task: { id: "BUILD-001", role: { primary: "frontend" } }, models, humanAuthorization: authorization }).eligible, false);
});

test("qualification: independent reviewer cannot be an implementation provider for the candidate", () => {
  const state = { provider_calls: [{ role: "backend", provider: "qwen", billable_dispatch: true }] };
  assert.equal(assertIndependentReviewer(state, "grok"), true);
  assert.throws(() => assertIndependentReviewer(state, "qwen"), /also implemented/);
});

test("qualification: provider ledger is append-only and minimal", () => {
  const initial = createLeanState("SPEC-999");
  const next = recordProviderCall(initial, { spec_id: "SPEC-999", task: "REVIEW-001", role: "reviewer", provider: "qwen", purpose: "independent review", attempt: 0, semantic_input_hash: "hash", billable_dispatch: true, transport: "PASS", parse: "PASS", accepted_result: "PASS" });
  assert.equal(initial.provider_calls.length, 0);
  assert.equal(next.provider_calls.length, 1);
  assert.equal("raw_response" in next.provider_calls[0], false);
});

test("qualification: provider attempts remain cumulative across candidate freeze", () => {
  const state = recordProviderCall(createLeanState("SPEC-999"), { spec_id: "SPEC-999", task: "REVIEW-001", role: "reviewer", provider: "qwen", purpose: "superseded review", attempt: 0, semantic_input_hash: "hash", billable_dispatch: true });
  const external = [{ type: "PROVIDER_CALL", payload: { task: "REVIEW-001", billable_dispatch: true, attempt: 1 } }];
  assert.equal(providerAttemptCount(state, external, "REVIEW-001"), 2);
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

test("qualification: approval and merge evidence remain bound to the immutable candidate", () => {
  const ci = { result: "PASS", head_sha: "candidate" };
  const review = { result: "PASS", head_sha: "candidate" };
  assert.equal(verifyFinalCandidate({ current_pr_head: "candidate", candidate_sha: "candidate", ci, independent_review: review }), true);
  assert.throws(() => verifyFinalCandidate({ current_pr_head: "changed", candidate_sha: "candidate", ci, independent_review: review }), /same frozen candidate/);
  const approval = recordHumanApprovalEvidence({ candidate_sha: "candidate", current_pr_head: "candidate", ci, independent_review: review, actor: "rookie", authority: "Product Owner", decision: "APPROVED" });
  assert.equal(readyForMergeEvidence({ candidate_sha: "candidate", current_pr_head: "candidate", ci, independent_review: review, human_approval: approval }).status, "READY_FOR_MERGE");
  assert.equal(verifyExactCandidateMerge({ candidate_sha: "candidate", merged_head_sha: "candidate", merge_sha: "merge", originMainContainsMerge: true }).status, "DONE");
  assert.throws(() => verifyExactCandidateMerge({ candidate_sha: "candidate", merged_head_sha: "other", merge_sha: "merge", originMainContainsMerge: true }), /exact frozen candidate/);
});

test("qualification: post-freeze evidence is append-only and rejects tracked mutation or HEAD drift", () => {
  const root = mkdtempSync(join(tmpdir(), "lean-candidate-evidence-"));
  const git = (args) => execFileSync("git", args, { cwd: root, encoding: "utf8" }).trim();
  try {
    git(["init", "-b", "feature/SPEC-999-smoke"]);
    git(["config", "user.name", "Framework Smoke"]);
    git(["config", "user.email", "framework@example.invalid"]);
    writeFileSync(join(root, "tracked.txt"), "candidate\n");
    git(["add", "."]); git(["commit", "-m", "candidate"]);
    const state = { ...createLeanState("SPEC-999"), lifecycle: "REVIEW", gate: null, semantic_input_digest: "digest" };
    const frozen = freezeCandidate(root, state, "REVIEW-001", "2026-08-23T00:00:00Z");
    recordCandidateCi(root, "SPEC-999", { result: "PASS", head_sha: frozen.candidate_sha });
    appendEvidence(root, "SPEC-999", frozen.candidate_sha, "INDEPENDENT_REVIEW", { result: "PASS", head_sha: frozen.candidate_sha, provider: "grok" });
    recordCandidateHumanApproval(root, "SPEC-999", { current_pr_head: frozen.candidate_sha, actor: "rookie", authority: "Product Owner", review_id: 42 });
    recordCandidateReadyForMerge(root, "SPEC-999", { current_pr_head: frozen.candidate_sha, pr: 9 });
    recordCandidateDone(root, "SPEC-999", { merged_head_sha: frozen.candidate_sha, merge_sha: "merge", originMainContainsMerge: true, pr: 9, actor: "rookie" });
    const status = verifyCandidateStatus(root, "SPEC-999", frozen.candidate_sha);
    assert.equal(status.human_approval.candidate_sha, frozen.candidate_sha);
    assert.equal(status.ready_for_merge.status, "READY_FOR_MERGE");
    assert.equal(status.done.status, "DONE");
    assert.deepEqual(candidateEvidence(root, "SPEC-999").records.map((record) => record.type), ["FINAL_CANDIDATE_FROZEN", "CI", "INDEPENDENT_REVIEW", "HUMAN_APPROVAL", "READY_FOR_MERGE", "DONE"]);
    assert.equal(git(["status", "--porcelain"]), "");
    writeFileSync(join(root, "tracked.txt"), "mutated\n");
    assert.throws(() => appendEvidence(root, "SPEC-999", frozen.candidate_sha, "HUMAN_APPROVAL", {}), /Tracked mutation/);
  } finally { rmSync(root, { recursive: true, force: true }); }
});

test("qualification: repaired candidate successor rebinds active evidence without rewriting history", () => {
  const root = mkdtempSync(join(tmpdir(), "lean-candidate-successor-"));
  const git = (args) => execFileSync("git", args, { cwd: root, encoding: "utf8" }).trim();
  try {
    git(["init", "-b", "feature/SPEC-999-successor"]);
    git(["config", "user.name", "Framework Smoke"]); git(["config", "user.email", "framework@example.invalid"]);
    writeFileSync(join(root, "product.txt"), "original\n"); git(["add", "."]); git(["commit", "-qm", "candidate"]);
    const state = { ...createLeanState("SPEC-999"), lifecycle: "REVIEW", semantic_input_digest: "digest" };
    const frozen = freezeCandidate(root, state, "REVIEW-001");
    writeFileSync(join(root, "product.txt"), "repaired\n"); git(["add", "."]); git(["commit", "-qm", "repair"]);
    const successor = git(["rev-parse", "HEAD"]);
    const base = git(["rev-parse", "HEAD~1"]);
    recordCandidateSuccessor(root, "SPEC-999", { predecessor_sha: frozen.candidate_sha, successor_sha: successor, base_sha: base, reason: "bounded provider compatibility repair" });
    appendEvidence(root, "SPEC-999", successor, "CI", { result: "PASS", head_sha: successor });
    const evidence = candidateEvidence(root, "SPEC-999");
    assert.equal(evidence.candidate_sha, successor);
    assert.deepEqual(evidence.records.map((record) => record.type), ["FINAL_CANDIDATE_FROZEN", "CANDIDATE_SUCCESSOR", "CI"]);
    assert.equal(evidence.records.filter((record) => record.type === "FINAL_CANDIDATE_FROZEN").length, 1);
    assert.equal(createReviewEvidencePackage(root, state, { candidateSha: successor }).package.base_sha, base);
  } finally { rmSync(root, { recursive: true, force: true }); }
});

test("qualification: review evidence package is exact, hashed, immutable, and provider-agnostic", () => {
  const root = mkdtempSync(join(tmpdir(), "lean-review-package-"));
  const git = (args) => execFileSync("git", args, { cwd: root, encoding: "utf8" }).trim();
  try {
    git(["init", "-b", "feature/SPEC-999-package"]);
    git(["config", "user.name", "Framework Smoke"]); git(["config", "user.email", "framework@example.invalid"]);
    writeFileSync(join(root, "base.txt"), "base\n");
    git(["add", "."]); git(["commit", "-m", "base"]);
    writeFileSync(join(root, "candidate.txt"), "immutable candidate\n");
    git(["add", "."]); git(["commit", "-m", "candidate"]);
    const state = { ...createLeanState("SPEC-999"), lifecycle: "REVIEW", semantic_input_digest: "digest", contract_freeze: { manifest: { invariants: ["INV-001"], scenarios: ["SCN-001"] } } };
    const frozen = freezeCandidate(root, state, "REVIEW-001", "2026-08-23T00:00:00Z");
    const packageInfo = createReviewEvidencePackage(root, state, { candidateSha: frozen.candidate_sha, validationResults: [{ type: "CI", result: "PASS", head_sha: frozen.candidate_sha }] });
    const packaged = JSON.parse(readFileSync(packageInfo.path, "utf8"));
    assert.equal(packaged.exact_candidate_sha, frozen.candidate_sha);
    assert.equal(packaged.candidate_files["candidate.txt"], "immutable candidate\n");
    assert.deepEqual(packaged.frozen_invariants, ["INV-001"]);
    assert.equal(packaged.package_digest, packageInfo.digest);
    assert.equal(statSync(packageInfo.path).mode & 0o222, 0);
    assert.equal(createReviewEvidencePackage(root, state, { candidateSha: frozen.candidate_sha }).digest, packageInfo.digest);
  } finally { rmSync(root, { recursive: true, force: true }); }
});

test("qualification: remote reviewer receives complete verified package content without a local path", () => {
  const root = mkdtempSync(join(tmpdir(), "lean-review-transport-"));
  const git = (args) => execFileSync("git", args, { cwd: root, encoding: "utf8" }).trim();
  try {
    git(["init", "-b", "feature/SPEC-999-transport"]);
    git(["config", "user.name", "Framework Smoke"]); git(["config", "user.email", "framework@example.invalid"]);
    writeFileSync(join(root, "base.txt"), "base\n"); git(["add", "."]); git(["commit", "-m", "base"]);
    writeFileSync(join(root, "candidate.txt"), "immutable candidate\n"); git(["add", "."]); git(["commit", "-m", "candidate"]);
    const state = { ...createLeanState("SPEC-999"), lifecycle: "REVIEW", semantic_input_digest: "digest", contract_freeze: { manifest: { invariants: ["INV-001"], scenarios: ["SCN-001"] } } };
    const frozen = freezeCandidate(root, state, "REVIEW-001", "2026-08-23T00:00:00Z");
    const packageInfo = createReviewEvidencePackage(root, state, { candidateSha: frozen.candidate_sha, validationResults: [{ type: "CI", result: "PASS", head_sha: frozen.candidate_sha }] });
    const payload = prepareReviewEvidenceTransport(packageInfo, { candidateSha: frozen.candidate_sha, maxPayloadBytes: 100_000 });
    assert.equal(payload.transport, "inline_verified_json");
    assert.equal(JSON.parse(payload.payload).candidate_files["candidate.txt"], "immutable candidate\n");
    const task = { id: "REVIEW-001", title: "review", type: "review", role: { primary: "reviewer" }, scope: { allowed: [], forbidden: [] }, execution: { timeout_minutes: 1 } };
    const loaded = { document: { feature: { spec: "base.txt", plan: "base.txt" } } };
    const prompt = taskPrompt(task, loaded, state, root, 0, payload);
    assert.match(prompt, /<review_evidence_package_json>/);
    assert.match(prompt, /immutable candidate/);
    assert.doesNotMatch(prompt, new RegExp(packageInfo.path.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")));
  } finally { rmSync(root, { recursive: true, force: true }); }
});

test("qualification: evidence transport fails closed on corruption, candidate drift, writable input, or oversize payload", () => {
  const root = mkdtempSync(join(tmpdir(), "lean-review-transport-blocked-"));
  const git = (args) => execFileSync("git", args, { cwd: root, encoding: "utf8" }).trim();
  try {
    git(["init", "-b", "feature/SPEC-999-transport-blocked"]);
    git(["config", "user.name", "Framework Smoke"]); git(["config", "user.email", "framework@example.invalid"]);
    writeFileSync(join(root, "candidate.txt"), "candidate\n"); git(["add", "."]); git(["commit", "-m", "candidate"]);
    const state = { ...createLeanState("SPEC-999"), lifecycle: "REVIEW", semantic_input_digest: "digest", contract_freeze: { manifest: { invariants: ["INV-001"], scenarios: ["SCN-001"] } } };
    const frozen = freezeCandidate(root, state, "REVIEW-001");
    const packageInfo = createReviewEvidencePackage(root, state, { candidateSha: frozen.candidate_sha });
    assert.throws(() => prepareReviewEvidenceTransport(packageInfo, { candidateSha: "different", maxPayloadBytes: 100_000 }), /BLOCKED_EVIDENCE_TRANSPORT.*candidate SHA/);
    assert.throws(() => prepareReviewEvidenceTransport(packageInfo, { candidateSha: frozen.candidate_sha, maxPayloadBytes: 1 }), /BLOCKED_EVIDENCE_TRANSPORT.*truncation is forbidden/);
    chmodSync(packageInfo.path, 0o644);
    assert.throws(() => prepareReviewEvidenceTransport(packageInfo, { candidateSha: frozen.candidate_sha, maxPayloadBytes: 100_000 }), /BLOCKED_EVIDENCE_TRANSPORT.*writable/);
    chmodSync(packageInfo.path, 0o444);
    assert.throws(() => prepareReviewEvidenceTransport({ ...packageInfo, digest: "corrupt" }, { candidateSha: frozen.candidate_sha, maxPayloadBytes: 100_000 }), /BLOCKED_EVIDENCE_TRANSPORT.*digest/);
  } finally { rmSync(root, { recursive: true, force: true }); }
});

test("qualification: evidence-only review retry follows successor lineage but remains single-use and reviewer-bound", () => {
  const records = [{ type: "INDEPENDENT_REVIEW", payload: { result: "BLOCKED_UNVERIFIABLE", head_sha: "candidate", provider: "grok" } }];
  const authorization = { approved: true, actor: "Human", reason: "make immutable evidence available" };
  assert.equal(historicalReviewRetryEligibility({ records, candidateSha: "candidate", reviewer: "grok", authorization }).eligible, true);
  assert.equal(historicalReviewRetryEligibility({ records, candidateSha: "changed", reviewer: "grok", authorization }).eligible, false);
  const successorRecords = [...records, { type: "CANDIDATE_SUCCESSOR", candidate_sha: "successor", payload: { predecessor_sha: "candidate", successor_sha: "successor" } }];
  assert.equal(historicalReviewRetryEligibility({ records: successorRecords, candidateSha: "successor", reviewer: "grok", authorization }).eligible, true);
  assert.equal(historicalReviewRetryEligibility({ records, candidateSha: "candidate", reviewer: "codex", authorization }).eligible, false);
  assert.equal(historicalReviewRetryEligibility({ records: [...successorRecords, { type: "REVIEW_RETRY_AUTHORIZED", payload: { candidate_sha: "candidate" } }], candidateSha: "successor", reviewer: "grok", authorization }).eligible, false);
  assert.equal(historicalReviewRetryEligibility({ records, candidateSha: "candidate", reviewer: "grok", authorization: { approved: true } }).eligible, false);
});

test("qualification: real future-SPEC path loads, validates, dry-runs, and resumes from five-file directory", () => {
  const root = mkdtempSync(join(tmpdir(), "lean-future-spec-"));
  const directory = join(root, "specs", "999-smoke");
  mkdirSync(directory, { recursive: true });
  const feature = { id: "SPEC-999", branch: "feature/SPEC-999-smoke", spec: "specs/999-smoke/spec.md", plan: "specs/999-smoke/plan.md" };
  const task = (id, role, dependencies, allowed) => ({ id, title: id, type: role === "reviewer" ? "review" : "backend", feature, role: { primary: role }, risk: "R1", dependencies, execution: { mode: role === "reviewer" ? "human_gated" : "automated", timeout_minutes: 10, database_mutating: role === "backend" }, scope: { allowed, forbidden: ["specs/999-smoke/spec.md"] }, budget: { repair_attempts: 2 }, gate: { human_required_on: role === "reviewer" ? ["feature_merge"] : [] } });
  writeFileSync(join(directory, "spec.md"), spec);
  writeFileSync(join(directory, "plan.md"), "# Plan");
  writeFileSync(join(directory, "review.md"), "# Review");
  writeFileSync(join(directory, "tasks.yaml"), YAML.stringify({ version: "0.2.0", readiness: "BUILDING_READY", feature, tasks: [task("BUILD-001", "backend", [], ["apps/api/**"]), task("REVIEW-001", "reviewer", ["BUILD-001"], ["specs/999-smoke/review.md"])] }));
  const state = { ...createLeanState("SPEC-999", "head"), lifecycle: "BUILDING", gate: null, semantic_input_digest: "digest", contract_freeze: { decision: "APPROVED", manifest: { invariants: ["INV-001"], scenarios: ["SCN-001"] } }, evidence: { integrated_tasks: [] } };
  writeFileSync(join(directory, "state.json"), JSON.stringify(state));
  try {
    const loaded = loadFeatureDocument("SPEC-999", root);
    assert.equal(loaded.kind, "lean");
    assert.equal(validateLeanBuildingDocument(loaded).waves.length, 2);
    assert.deepEqual(leanResumePlan(loaded).next, ["BUILD-001"]);
    const completed = { ...state, evidence: { integrated_tasks: ["BUILD-001"] } };
    writeFileSync(join(directory, "state.json"), JSON.stringify(completed));
    assert.deepEqual(leanResumePlan(loadFeatureDocument("SPEC-999", root)).next, ["REVIEW-001"]);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("V0.3 artifact compatibility accepts matching tasks/state and rejects mismatches", () => {
  const root = mkdtempSync(join(tmpdir(), "lean-v03-compat-"));
  const directory = join(root, "specs", "999-v03");
  mkdirSync(directory, { recursive: true });
  const feature = { id: "SPEC-999", branch: "feature/SPEC-999-v03", spec: "specs/999-v03/spec.md", plan: "specs/999-v03/plan.md" };
  const task = { id: "BUILD-001", title: "Build", type: "backend", feature, role: { primary: "backend" }, risk: "R1", dependencies: [], execution: { mode: "automated", timeout_minutes: 10, database_mutating: false }, scope: { allowed: ["output.txt"], forbidden: [feature.spec] }, budget: { repair_attempts: 1 }, gate: { human_required_on: [] } };
  const tasksText = YAML.stringify({ version: "0.3.0", readiness: "BUILDING_READY", feature, tasks: [task] });
  writeFileSync(join(directory, "spec.md"), spec);
  writeFileSync(join(directory, "plan.md"), "# Plan\nExecutable plan\n");
  writeFileSync(join(directory, "tasks.yaml"), tasksText);
  writeFileSync(join(directory, "review.md"), "# Review\n");
  const manifest = contractManifest(spec, "# Plan\nExecutable plan\n", tasksText);
  const base = createLeanState("SPEC-999", "head", undefined, "0.3.0");
  const state = { ...base, lifecycle: "BUILDING", gate: null, semantic_input_digest: manifest.semantic_input_digest, contract_freeze: { decision: "APPROVED", semantic_input_digest: manifest.semantic_input_digest, manifest: manifest.manifest }, evidence: { integrated_tasks: [] } };
  writeFileSync(join(directory, "state.json"), JSON.stringify(state));
  try {
    assert.equal(validateLeanBuildingDocument(loadFeatureDocument("SPEC-999", root)).state.version, "0.3.0");
    writeFileSync(join(directory, "state.json"), JSON.stringify({ ...state, version: "0.2.0" }));
    assert.throws(() => validateLeanBuildingDocument(loadFeatureDocument("SPEC-999", root)), /identity\/version mismatch/);
    writeFileSync(join(directory, "state.json"), JSON.stringify({ ...state, spec_id: "SPEC-998" }));
    assert.throws(() => validateLeanBuildingDocument(loadFeatureDocument("SPEC-999", root)), /identity\/version mismatch/);
    writeFileSync(join(directory, "tasks.yaml"), tasksText.replace("version: 0.3.0", "version: 0.4.0"));
    assert.throws(() => validateLeanBuildingDocument(loadFeatureDocument("SPEC-999", root)), /Unsupported Lean artifact version/);
  } finally { rmSync(root, { recursive: true, force: true }); }
});

test("qualification: BUILDING rejects plan or DAG drift after Contract Freeze", () => {
  const root = mkdtempSync(join(tmpdir(), "lean-semantic-drift-"));
  const directory = join(root, "specs", "999-smoke");
  mkdirSync(directory, { recursive: true });
  const feature = { id: "SPEC-999", branch: "feature/SPEC-999-smoke", spec: "specs/999-smoke/spec.md", plan: "specs/999-smoke/plan.md" };
  const tasksText = YAML.stringify({ version: "0.2.0", readiness: "BUILDING_READY", feature, tasks: [{ id: "BUILD-001", title: "Build", type: "backend", feature, role: { primary: "backend" }, risk: "R1", dependencies: [], execution: { mode: "automated", timeout_minutes: 10, database_mutating: false }, scope: { allowed: ["output.txt"], forbidden: [feature.spec] }, budget: { repair_attempts: 1 }, gate: { human_required_on: [] } }] });
  writeFileSync(join(directory, "spec.md"), spec);
  writeFileSync(join(directory, "plan.md"), "# Plan\nFrozen\n");
  writeFileSync(join(directory, "tasks.yaml"), tasksText);
  writeFileSync(join(directory, "review.md"), "# Review\n");
  const frozen = contractManifest(spec, "# Plan\nFrozen\n", tasksText);
  const state = { ...createLeanState("SPEC-999"), lifecycle: "BUILDING", gate: null, semantic_input_digest: frozen.semantic_input_digest, contract_freeze: { decision: "APPROVED", semantic_input_digest: frozen.semantic_input_digest, manifest: frozen.manifest }, evidence: { integrated_tasks: [] } };
  writeFileSync(join(directory, "state.json"), JSON.stringify(state));
  try {
    assert.equal(validateLeanBuildingDocument(loadFeatureDocument("SPEC-999", root)).state.lifecycle, "BUILDING");
    writeFileSync(join(directory, "plan.md"), "# Plan\nChanged\n");
    assert.throws(() => validateLeanBuildingDocument(loadFeatureDocument("SPEC-999", root)), /re-freeze is required/);
  } finally { rmSync(root, { recursive: true, force: true }); }
});

test("qualification: formal future-SPEC resume dispatches and integrates the next BUILDING task exactly once", async () => {
  const root = mkdtempSync(join(tmpdir(), "lean-formal-dispatch-"));
  const directory = join(root, "specs", "999-smoke");
  const aiRoot = join(root, ".ai");
  mkdirSync(directory, { recursive: true });
  mkdirSync(join(aiRoot, "worktrees"), { recursive: true });
  const git = (args, cwd = root) => execFileSync("git", args, { cwd, encoding: "utf8" }).trim();
  const feature = { id: "SPEC-999", branch: "feature/SPEC-999-smoke", spec: "specs/999-smoke/spec.md", plan: "specs/999-smoke/plan.md" };
  const task = (id, role, dependencies, allowed) => ({ id, title: id, type: role === "reviewer" ? "review" : "backend", feature, role: { primary: role }, risk: "R1", dependencies, execution: { mode: role === "reviewer" ? "human_gated" : "automated", timeout_minutes: 10, database_mutating: role === "backend" }, scope: { allowed, forbidden: ["specs/999-smoke/spec.md"] }, budget: { repair_attempts: 2 }, gate: { human_required_on: role === "reviewer" ? ["feature_merge"] : [] } });
  writeFileSync(join(directory, "spec.md"), spec);
  writeFileSync(join(directory, "plan.md"), "# Plan");
  writeFileSync(join(directory, "review.md"), "# Review");
  writeFileSync(join(directory, "tasks.yaml"), YAML.stringify({ version: "0.2.0", readiness: "BUILDING_READY", feature, tasks: [task("BUILD-001", "backend", [], ["output.txt"]), task("REVIEW-001", "reviewer", ["BUILD-001"], ["specs/999-smoke/review.md"])] }));
  const state = { ...createLeanState("SPEC-999", "head"), lifecycle: "BUILDING", gate: null, semantic_input_digest: "digest", contract_freeze: { decision: "APPROVED", manifest: { invariants: ["INV-001"], scenarios: ["SCN-001"] } }, evidence: { integrated_tasks: [] } };
  writeFileSync(join(directory, "state.json"), JSON.stringify(state));
  git(["init", "-b", "feature/SPEC-999-smoke"]);
  git(["config", "user.name", "Framework Smoke"]);
  git(["config", "user.email", "framework@example.invalid"]);
  git(["add", "."]);
  git(["commit", "-m", "fixture"]);
  const adapters = {
    codex: { healthcheck: () => ({ cli: true, authenticated: true }), run: async (_task, _prompt, worktree) => { writeFileSync(join(worktree, "output.txt"), "built\n"); return { ok: true, stdout: "done", stderr: "" }; } },
    qwen: { healthcheck: () => ({ cli: true, authenticated: true }), run: async () => ({ ok: true, stdout: JSON.stringify({ result: "PASS", summary: "Exact-HEAD review passed.", blocking_findings: [], optional_suggestions: [] }), stderr: "" }) },
    grok: { healthcheck: () => ({ cli: true, authenticated: true }), run: async () => ({ ok: true, stdout: JSON.stringify({ result: "PASS", summary: "Exact-HEAD review passed.", blocking_findings: [], optional_suggestions: [] }), stderr: "" }) },
  };
  try {
    let loaded = loadFeatureDocument("SPEC-999", root);
    const result = await runLeanPipeline({ repoRoot: root, aiRoot, loaded, plan: leanResumePlan(loaded), models: { role_router: { backend: { primary: "codex" }, reviewer: { primary: "qwen" } } }, providers: { providers: { codex: {}, qwen: {} } }, config: { provider_call_limits: { codex: 1, qwen: 1 }, worktree_root: ".ai/worktrees", reviewer_evidence_transport: { max_payload_bytes: 100_000 } }, hooks: { createAdapters: () => adapters, preflight: () => {}, validateTask: () => {} } });
    assert.equal(result.task, "BUILD-001");
    assert.equal(readFileSync(join(root, "output.txt"), "utf8"), "built\n");
    loaded = loadFeatureDocument("SPEC-999", root);
    assert.deepEqual(leanResumePlan(loaded).next, ["REVIEW-001"]);
    assert.equal(JSON.parse(readFileSync(join(directory, "state.json"), "utf8")).provider_calls.filter((event) => event.task === "BUILD-001" && event.billable_dispatch).length, 1);
    assert.equal(git(["status", "--porcelain", "--untracked-files=no"]), "");
    const beforeReviewCommitCount = Number(git(["rev-list", "--count", "HEAD"]));
    const reviewResult = await runLeanPipeline({ repoRoot: root, aiRoot, loaded, plan: leanResumePlan(loaded), models: { role_router: { backend: { primary: "codex" }, reviewer: { primary: "qwen" } } }, providers: { providers: { codex: {}, qwen: {} } }, config: { provider_call_limits: { codex: 1, qwen: 1 }, worktree_root: ".ai/worktrees", reviewer_evidence_transport: { max_payload_bytes: 100_000 } }, hooks: { createAdapters: () => adapters, preflight: () => {} } });
    assert.equal(reviewResult.result, "PASS");
    const reviewedState = JSON.parse(readFileSync(join(directory, "state.json"), "utf8"));
    assert.equal(reviewedState.lifecycle, "REVIEW");
    assert.deepEqual(reviewedState.evidence.integrated_tasks, ["BUILD-001"]);
    assert.equal(Number(git(["rev-list", "--count", "HEAD"])), beforeReviewCommitCount + 1);
    const frozenEvidence = candidateEvidence(root, "SPEC-999");
    assert.equal(frozenEvidence.candidate_sha, git(["rev-parse", "HEAD"]));
    assert.equal(frozenEvidence.records.filter((record) => record.type === "PROVIDER_CALL" && record.payload.task === "REVIEW-001" && record.payload.billable_dispatch).length, 1);
    assert.equal(frozenEvidence.records.filter((record) => record.type === "INDEPENDENT_REVIEW" && record.payload.result === "PASS").length, 1);
    assert.match(readFileSync(join(directory, "review.md"), "utf8"), /non-HEAD-mutating evidence ledger/);
    assert.equal(git(["status", "--porcelain", "--untracked-files=no"]), "");
    loaded = loadFeatureDocument("SPEC-999", root);
    const reusedReview = await runLeanPipeline({ repoRoot: root, aiRoot, loaded, plan: leanResumePlan(loaded), models: { role_router: { backend: { primary: "codex" }, reviewer: { primary: "qwen" } } }, providers: { providers: { codex: {}, qwen: {} } }, config: { provider_call_limits: { codex: 1, qwen: 1 }, worktree_root: ".ai/worktrees", reviewer_evidence_transport: { max_payload_bytes: 100_000 } }, hooks: { createAdapters: () => adapters, preflight: () => {} } });
    assert.equal(reusedReview.reused, true);
    assert.equal(candidateEvidence(root, "SPEC-999").records.filter((record) => record.type === "PROVIDER_CALL" && record.payload.billable_dispatch).length, 1);
    assert.equal(git(["rev-parse", "HEAD"]), frozenEvidence.candidate_sha);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

function repairFixture(prefix) {
  const root = mkdtempSync(join(tmpdir(), prefix));
  const directory = join(root, "specs", "999-repair");
  const aiRoot = join(root, ".ai");
  mkdirSync(directory, { recursive: true });
  mkdirSync(join(aiRoot, "worktrees"), { recursive: true });
  const git = (args, cwd = root) => execFileSync("git", args, { cwd, encoding: "utf8" }).trim();
  const feature = { id: "SPEC-999", branch: "feature/SPEC-999-repair", spec: "specs/999-repair/spec.md", plan: "specs/999-repair/plan.md" };
  const build = { id: "BUILD-001", title: "Build repair smoke", type: "backend", feature, role: { primary: "backend" }, risk: "R1", dependencies: [], execution: { mode: "automated", timeout_minutes: 10, database_mutating: false }, scope: { allowed: ["output.txt"], forbidden: ["forbidden.txt", feature.spec] }, budget: { repair_attempts: 2 }, gate: { human_required_on: [] } };
  writeFileSync(join(directory, "spec.md"), spec);
  writeFileSync(join(directory, "plan.md"), "# Plan\nFrozen repair smoke.\n");
  writeFileSync(join(directory, "review.md"), "# Review\n");
  writeFileSync(join(directory, "tasks.yaml"), YAML.stringify({ version: "0.2.0", readiness: "BUILDING_READY", feature, tasks: [build] }));
  const frozen = contractManifest(spec, "# Plan\nFrozen repair smoke.\n", readFileSync(join(directory, "tasks.yaml"), "utf8"));
  const state = { ...createLeanState("SPEC-999"), lifecycle: "BUILDING", gate: null, semantic_input_digest: frozen.semantic_input_digest, contract_freeze: { decision: "APPROVED", semantic_input_digest: frozen.semantic_input_digest, manifest: frozen.manifest }, evidence: { integrated_tasks: [] } };
  writeFileSync(join(directory, "state.json"), JSON.stringify(state));
  git(["init", "-b", feature.branch]);
  git(["config", "user.name", "Framework Repair Smoke"]);
  git(["config", "user.email", "framework@example.invalid"]);
  git(["add", "."]); git(["commit", "-m", "fixture"]);
  const invoke = (adapter, extraHooks = {}) => {
    const loaded = loadFeatureDocument("SPEC-999", root);
    return runLeanPipeline({ repoRoot: root, aiRoot, loaded, plan: leanResumePlan(loaded), models: { role_router: { backend: { primary: "qwen" } } }, providers: { providers: { qwen: {} } }, config: { provider_call_limits: { qwen: 4 }, worktree_root: ".ai/worktrees" }, hooks: { createAdapters: () => ({ qwen: adapter }), preflight: () => {}, validateTask: () => {}, ...extraHooks } });
  };
  const commitState = (message) => { git(["add", relativePath(directory, "state.json")]); git(["commit", "-m", message]); };
  return { root, directory, build, git, invoke, commitState };
}

function relativePath(directory, name) {
  return `specs/${directory.split("/").at(-1)}/${name}`;
}

test("qualification: failed BUILD propagates repair context and successful scoped repair resumes", async () => {
  const fixture = repairFixture("lean-repair-context-");
  let calls = 0;
  let repairPrompt = "";
  const adapter = {
    healthcheck: () => ({ cli: true, authenticated: true }),
    run: async (_task, prompt, worktree) => {
      calls += 1;
      if (calls === 1) return { ok: false, stdout: "", stderr: "ruff check failed: F401 unused import" };
      repairPrompt = prompt;
      writeFileSync(join(worktree, "output.txt"), "bounded repair\n");
      return { ok: true, stdout: "repaired", stderr: "" };
    },
  };
  try {
    await assert.rejects(fixture.invoke(adapter), /ruff check failed/);
    fixture.commitState("record initial blocker");
    const result = await fixture.invoke(adapter);
    assert.equal(result.result, "INTEGRATED");
    assert.match(repairPrompt, /REPAIR CONTEXT/);
    assert.match(repairPrompt, /Current attempt: 1/);
    assert.match(repairPrompt, /Previous attempt result: BLOCKED/);
    assert.match(repairPrompt, /ruff check failed: F401 unused import/);
    assert.match(repairPrompt, /Allowed modification scope: output.txt/);
    assert.match(repairPrompt, /Unrelated feature changes.*prohibited/);
    assert.equal(readFileSync(join(fixture.root, "output.txt"), "utf8"), "bounded repair\n");
    const state = JSON.parse(readFileSync(join(fixture.directory, "state.json"), "utf8"));
    assert.deepEqual(state.evidence.integrated_tasks, ["BUILD-001"]);
    assert.equal(state.current_blocker, null);
    assert.equal(state.provider_calls.filter((item) => item.billable_dispatch).length, 2);
  } finally { rmSync(fixture.root, { recursive: true, force: true }); }
});

test("qualification: repair scope violations and unresolved no-change repairs remain blocked", async () => {
  for (const mode of ["forbidden", "no-change"]) {
    const fixture = repairFixture(`lean-repair-${mode}-`);
    let calls = 0;
    const prompts = [];
    const adapter = {
      healthcheck: () => ({ cli: true, authenticated: true }),
      run: async (_task, prompt, worktree) => {
        calls += 1;
        if (calls === 1) return { ok: false, stdout: "", stderr: "required check failed" };
        prompts.push(prompt);
        if (mode === "forbidden") writeFileSync(join(worktree, "forbidden.txt"), "unrelated\n");
        return { ok: true, stdout: "done", stderr: "" };
      },
    };
    try {
      await assert.rejects(fixture.invoke(adapter), /required check failed/);
      fixture.commitState("record initial blocker");
      if (mode === "forbidden") {
        await assert.rejects(fixture.invoke(adapter), /scope validation failed/);
      } else {
        await assert.rejects(fixture.invoke(adapter), /unresolved repair produced no changes/);
        fixture.commitState("record unresolved repair");
        await assert.rejects(fixture.invoke(adapter), /unresolved repair produced no changes/);
        assert.match(prompts[1], /Current attempt: 2/);
        assert.match(prompts[1], /persisted repair context remains required/);
      }
      const state = JSON.parse(readFileSync(join(fixture.directory, "state.json"), "utf8"));
      assert.deepEqual(state.evidence.integrated_tasks, []);
    } finally { rmSync(fixture.root, { recursive: true, force: true }); }
  }
});

test("qualification: structured persisted repair request remains the prompt authority", () => {
  const task = { id: "BUILD-001", role: { primary: "backend" }, scope: { allowed: ["allowed.py"], generated: [] } };
  const state = { evidence: { repair_requests: [{ task: "BUILD-001", reason: "backend CI failed", failing_validation: "ruff check", objective: "remove only unused imports" }] }, provider_calls: [{ task: "BUILD-001", attempt: 0, billable_dispatch: false, accepted_result: "INTEGRATED" }], events: [], current_blocker: { message: "F401 in API tests" } };
  assert.deepEqual(buildRepairContext(state, task, 1), {
    attempt: 1,
    previous_attempt_result: "INTEGRATED",
    failing_validation_or_check: "ruff check",
    blocker_summary: "F401 in API tests",
    repair_objective: "remove only unused imports",
    allowed_scope: ["allowed.py"],
  });
});

test("V0.3 single freeze requires an executable contract package", () => {
  const complete = contractManifest(spec, "# Plan\nExecutable plan", "version: 0.3.0\nreadiness: BUILDING_READY\ntasks:\n  - id: BUILD-001\n");
  assert.equal(complete.ok, true);
  const frozen = freezeContract(createLeanState("SPEC-999", null, undefined, "0.3.0"), complete, { actor: "human", authority: "Product Owner" });
  assert.equal(frozen.contract_freeze.manifest.executable_dag_present, true);
  const incomplete = contractManifest(spec, "# Plan\nPLANNING — Human Contract Freeze required.", "version: 0.3.0\ntasks: []\n");
  assert.throws(() => freezeContract(createLeanState("SPEC-999", null, undefined, "0.3.0"), incomplete, { actor: "human", authority: "Product Owner" }), /executable/);
});

test("V0.3 parallel checks preserve order while running concurrently", async () => {
  const started = [];
  const results = await runParallelChecks(["ruff", "tests", "security"].map((name) => ({ run: async () => { started.push(name); await new Promise((resolve) => setTimeout(resolve, 5)); return `${name}:PASS`; } })), { concurrency: 3 });
  assert.deepEqual(results, ["ruff:PASS", "tests:PASS", "security:PASS"]);
  assert.deepEqual(started.sort(), ["ruff", "security", "tests"]);
  assert.deepEqual(candidateCheckPlan({ candidateSha: "abc", risk: "R2" }).review_provider, "codex");
  assert.deepEqual(candidateCheckPlan({ candidateSha: "abc", risk: "R3" }).review_provider, "qwen");
});

test("V0.3 provider protocol permits one retry and then fails closed", () => {
  assert.equal(protocolRetryAllowed(0, 1), true);
  assert.equal(protocolRetryAllowed(1, 1), false);
});

test("V0.3 qualification attestation is reusable only for unchanged bindings", () => {
  const root = mkdtempSync(join(tmpdir(), "qualification-attestation-"));
  const path = join(root, "qualification.json");
  const binding = { frameworkSha: "framework", configDigest: "config", validatorVersion: "1" };
  try {
    const attestation = writeQualificationAttestation(path, binding, "PASS", "2026-08-23T00:00:00Z");
    assert.equal(attestation.key, qualificationKey(binding));
    assert.equal(reusableQualification(attestation, binding), true);
    assert.equal(readQualificationAttestation(path, binding).reason, "unchanged");
    assert.equal(readQualificationAttestation(path, { ...binding, configDigest: "changed" }).reusable, false);
  } finally { rmSync(root, { recursive: true, force: true }); }
});
