import { createHash, randomUUID } from "node:crypto";

export const leanStates = Object.freeze(["PLANNING", "BUILDING", "REVIEW", "DONE"]);
export const leanTransitions = Object.freeze({
  PLANNING: ["BUILDING"],
  BUILDING: ["PLANNING", "REVIEW"],
  REVIEW: ["PLANNING", "BUILDING", "DONE"],
  DONE: [],
});

export const runtimeFailureClassifications = Object.freeze([
  "PRE_DISPATCH_CONFIG_ERROR",
  "PROVIDER_RUNTIME_INCOMPATIBLE",
  "PROVIDER_BUDGET_EXHAUSTED",
  "IMPLEMENTATION_FAILURE",
]);

export function assertRuntimeFailureClassification(classification, { candidatePresent = false } = {}) {
  if (!runtimeFailureClassifications.includes(classification)) throw new Error(`Unknown runtime failure classification: ${classification}`);
  if (classification === "IMPLEMENTATION_FAILURE" && !candidatePresent) throw new Error("IMPLEMENTATION_FAILURE requires a valid implementation candidate");
  return true;
}

export function consumesSemanticRepairCycle(classification) {
  assertRuntimeFailureClassification(classification, { candidatePresent: classification === "IMPLEMENTATION_FAILURE" });
  return classification === "IMPLEMENTATION_FAILURE";
}

export function digest(value) {
  return createHash("sha256").update(typeof value === "string" ? value : JSON.stringify(value)).digest("hex");
}

export function boundedEvidenceText(value, maxBytes = 4096) {
  const text = String(value ?? "");
  const originalBytes = Buffer.byteLength(text, "utf8");
  if (originalBytes <= maxBytes) return text;
  if (!Number.isSafeInteger(maxBytes) || maxBytes < 256) throw new Error("Evidence text limit must be an integer of at least 256 bytes");
  const marker = `\n...[bounded state evidence; original_bytes=${originalBytes}; sha256=${digest(text)}]...\n`;
  const available = maxBytes - Buffer.byteLength(marker, "utf8");
  if (available <= 0) throw new Error("Evidence text limit is too small for integrity metadata");
  const source = Buffer.from(text, "utf8");
  const prefixBytes = Math.ceil(available / 2);
  const suffixBytes = Math.floor(available / 2);
  const prefix = source.subarray(0, prefixBytes).toString("utf8").replace(/\uFFFD$/u, "");
  const suffix = source.subarray(source.length - suffixBytes).toString("utf8").replace(/^\uFFFD/u, "");
  const bounded = `${prefix}${marker}${suffix}`;
  return Buffer.byteLength(bounded, "utf8") <= maxBytes ? bounded : Buffer.from(bounded, "utf8").subarray(0, maxBytes).toString("utf8").replace(/\uFFFD$/u, "");
}

export function transitionLean(state, next, event = {}) {
  if (!leanTransitions[state.lifecycle]?.includes(next)) throw new Error(`Invalid Lean lifecycle transition: ${state.lifecycle} -> ${next}`);
  return appendEvent({ ...state, lifecycle: next, gate: null, current_blocker: null }, { type: "LIFECYCLE_TRANSITION", from: state.lifecycle, to: next, ...event });
}

export function appendEvent(state, event, now = new Date().toISOString()) {
  return { ...state, events: [...(state.events ?? []), { id: randomUUID(), at: now, ...event }] };
}

export function createLeanState(specId, headSha = null, now = new Date().toISOString(), version = "0.2.0") {
  return {
    version, spec_id: specId, lifecycle: "PLANNING", gate: "CONTRACT_FREEZE_REQUIRED",
    current_blocker: null, head_sha: headSha, semantic_input_digest: null, contract_freeze: null,
    evidence: {}, provider_calls: [], events: [{ id: randomUUID(), at: now, type: "SPEC_INITIALIZED" }], merge: null, cleanup: [],
  };
}

function ids(text, prefix) {
  return [...text.matchAll(new RegExp(`^#{2,6}\\s+(${prefix}-[0-9]{3})\\b`, "gm"))].map((match) => match[1]);
}

export function contractManifest(spec, plan, tasks) {
  const invariants = ids(spec, "INV");
  const scenarios = ids(spec, "SCN");
  const duplicates = [...invariants, ...scenarios].filter((id, index, all) => all.indexOf(id) !== index);
  const requiredSections = ["Objective", "Scope", "Invariants", "Scenarios", "Out of Scope"];
  const missingSections = requiredSections.filter((name) => !new RegExp(`^#{1,6}\\s+${name}\\s*$`, "im").test(spec));
  const errors = [];
  const planReady = !/PLANNING\s*[—-]\s*Human Contract Freeze required/i.test(plan) && plan.trim().length > 0;
  const executableDagPresent = /readiness:\s*BUILDING_READY/i.test(tasks) && /tasks:\s*\n(?:\s+-|\s+\[)/i.test(tasks);
  if (!invariants.length) errors.push("Product Contract must define at least one INV-NNN heading");
  if (!scenarios.length) errors.push("Product Contract must define at least one SCN-NNN heading");
  if (duplicates.length) errors.push(`Duplicate contract identifiers: ${[...new Set(duplicates)].join(", ")}`);
  if (missingSections.length) errors.push(`Missing Product Contract sections: ${missingSections.join(", ")}`);
  if (/version:\s*0\.3\.0/i.test(tasks) && !planReady) errors.push("V0.3 Contract package plan is still marked PLANNING");
  if (/version:\s*0\.3\.0/i.test(tasks) && !executableDagPresent) errors.push("V0.3 Contract package must contain an executable BUILDING_READY DAG");
  const normalized = { invariants, scenarios, non_goals_present: !missingSections.includes("Out of Scope"), plan_ready: planReady, executable_dag_present: executableDagPresent, spec_hash: digest(spec), plan_hash: digest(plan), tasks_hash: digest(tasks) };
  return { ok: errors.length === 0, errors, manifest: normalized, semantic_input_digest: digest(normalized) };
}

export function freezeContract(state, validation, { actor, authority, decision = "APPROVED", timestamp = new Date().toISOString() }) {
  if (state.lifecycle !== "PLANNING" || state.gate !== "CONTRACT_FREEZE_REQUIRED") throw new Error("Contract Freeze is only valid in PLANNING");
  if (!validation.ok) throw new Error(`Contract validation failed: ${validation.errors.join("; ")}`);
  if (state.version === "0.3.0" && (!validation.manifest.plan_ready || !validation.manifest.executable_dag_present)) {
    throw new Error("V0.3 Contract Freeze requires the complete executable spec/plan/tasks/DAG package");
  }
  if (!actor || !authority || decision !== "APPROVED") throw new Error("Contract Freeze requires approved actor and authority");
  const contract_freeze = { decision, actor, authority, timestamp, semantic_input_digest: validation.semantic_input_digest, manifest: validation.manifest };
  return transitionLean({ ...state, contract_freeze, semantic_input_digest: validation.semantic_input_digest }, "BUILDING", { type: "HUMAN_CONTRACT_FREEZE", actor, authority, semantic_input_digest: validation.semantic_input_digest });
}

export function contractDelta(frozenManifest, currentManifest, approvedIdentifiers = []) {
  const changed = Object.keys(currentManifest).filter((key) => JSON.stringify(currentManifest[key]) !== JSON.stringify(frozenManifest[key]));
  const unauthorized = changed.filter((key) => !approvedIdentifiers.includes(key));
  return { material: changed.length > 0, changed, unauthorized, allowed: unauthorized.length === 0 };
}

export function reviewScope(freeze) {
  if (!freeze?.manifest) throw new Error("Frozen Contract manifest is required");
  return { invariants: [...freeze.manifest.invariants], scenarios: [...freeze.manifest.scenarios] };
}

export function evidenceKey({ head_sha, semantic_input_digest, config_digest }) {
  if (!head_sha || !semantic_input_digest || !config_digest) throw new Error("Evidence requires HEAD, semantic input, and config digests");
  return digest({ head_sha, semantic_input_digest, config_digest });
}

export function reusableEvidence(evidence, binding) {
  return Boolean(evidence?.result && evidence.key === evidenceKey(binding));
}

import { collectPreflightBlockers } from "./preflight.mjs";

export function routeReviewer() {
  return "codex";
}

export function routeReviewerForRisk(taskRisk = "R2", { normal = "codex", escalation = "qwen" } = {}) {
  return taskRisk === "R3" ? escalation : normal;
}

export function providerPreflight({ route, authenticated, budgetRemaining, worktreeReady, dependenciesReady, servicesReady, reusable = false }) {
  const result = collectPreflightBlockers({ route, authenticated, budgetRemaining, worktreeReady, dependenciesReady, servicesReady, runtimeQualification: { runtime_qualification_result: "PASS" } });
  const failures = result.blockers.map((blocker) => blocker.message);
  return { ok: reusable || result.ok, dispatch: !reusable && result.ok, reusable, failures, blockers: result.blockers };
}

export function recordProviderCall(state, event) {
  const required = ["spec_id", "task", "role", "provider", "purpose", "attempt", "semantic_input_hash", "billable_dispatch"];
  const missing = required.filter((key) => event[key] === undefined || event[key] === null);
  if (missing.length) throw new Error(`Provider event missing: ${missing.join(", ")}`);
  return { ...state, provider_calls: [...state.provider_calls, { call_id: event.call_id ?? randomUUID(), timestamp: event.timestamp ?? new Date().toISOString(), ...event }] };
}

export function providerAttemptCount(state, externalRecords, taskId) {
  const tracked = (state.provider_calls ?? []).filter((event) => event.task === taskId && event.billable_dispatch).length;
  const postFreeze = (externalRecords ?? []).filter((record) => record.type === "PROVIDER_CALL" && record.payload?.task === taskId && record.payload.billable_dispatch).length;
  return tracked + postFreeze;
}

export function readyForHumanReview(state, { pr, head_sha, ci, independent_review, material_changes, known_risks }) {
  if (state.lifecycle !== "REVIEW") throw new Error("Human review package requires REVIEW lifecycle");
  if (!pr || !head_sha || ci?.head_sha !== head_sha || ci.result !== "PASS" || independent_review?.head_sha !== head_sha || independent_review.result !== "PASS") {
    throw new Error("Exact-HEAD CI and independent review PASS evidence are required");
  }
  return appendEvent({ ...state, gate: "READY_FOR_HUMAN_REVIEW", head_sha, evidence: { ...state.evidence, ci, independent_review, review_package: { pr, head_sha, material_changes, known_risks } } }, { type: "READY_FOR_HUMAN_REVIEW", head_sha, pr });
}

export function verifyFinalCandidate({ current_pr_head, candidate_sha, ci, independent_review }) {
  if (!candidate_sha || current_pr_head !== candidate_sha || ci?.head_sha !== candidate_sha || ci?.result !== "PASS" || independent_review?.head_sha !== candidate_sha || independent_review?.result !== "PASS") {
    throw new Error("Current PR HEAD, CI, and independent review must PASS on the same frozen candidate SHA");
  }
  return true;
}

export function recordHumanApprovalEvidence({ candidate_sha, current_pr_head, ci, independent_review, actor, authority, decision, timestamp = new Date().toISOString() }) {
  verifyFinalCandidate({ current_pr_head, candidate_sha, ci, independent_review });
  if (!actor || !authority || decision !== "APPROVED") throw new Error("Human Approval requires an approved actor and authority");
  return { candidate_sha, actor, authority, decision, timestamp };
}

export function readyForMergeEvidence({ candidate_sha, current_pr_head, ci, independent_review, human_approval }) {
  verifyFinalCandidate({ current_pr_head, candidate_sha, ci, independent_review });
  if (human_approval?.decision !== "APPROVED" || human_approval.candidate_sha !== candidate_sha) throw new Error("READY_FOR_MERGE requires Human Approval bound to the frozen candidate");
  return { status: "READY_FOR_MERGE", candidate_sha };
}

export function completeFromHumanMerge(state, { pr, approved_head_sha, merge_sha, ci, originMainContainsMerge, actor, merged_at }) {
  if (state.lifecycle !== "REVIEW" || state.gate !== "READY_FOR_HUMAN_REVIEW") throw new Error("SPEC is not ready for Human GitHub merge verification");
  if (!pr?.merged || !merge_sha || !originMainContainsMerge || ci?.result !== "PASS" || ci?.head_sha !== approved_head_sha || state.head_sha !== approved_head_sha) throw new Error("DONE requires merged PR, merge SHA, exact-HEAD CI, and origin/main ancestry");
  const next = transitionLean({ ...state, merge: { pr: pr.number, merge_sha, approved_head_sha, actor, merged_at } }, "DONE", { type: "HUMAN_GITHUB_MERGE_VERIFIED", merge_sha, actor });
  return next;
}

export function verifyExactCandidateMerge({ candidate_sha, merged_head_sha, merge_sha, originMainContainsMerge }) {
  if (!candidate_sha || merged_head_sha !== candidate_sha || !merge_sha || !originMainContainsMerge) throw new Error("Merge must contain the exact frozen candidate SHA on origin/main");
  return { status: "DONE", candidate_sha, merge_sha };
}

export function recordCleanup(state, result) {
  return { ...state, cleanup: [...(state.cleanup ?? []), { at: new Date().toISOString(), ...result }] };
}
