import { createHash, randomUUID } from "node:crypto";
import { execFileSync } from "node:child_process";
import { appendFileSync, existsSync, mkdirSync, readFileSync } from "node:fs";
import { dirname, isAbsolute, join, resolve } from "node:path";
import { recordHumanApprovalEvidence, readyForMergeEvidence, verifyExactCandidateMerge, verifyFinalCandidate } from "./lean-framework.mjs";

function git(repoRoot, args) {
  return execFileSync("git", args, { cwd: repoRoot, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] }).trim();
}

function digest(value) {
  return createHash("sha256").update(value).digest("hex");
}

export function evidenceLedgerPath(repoRoot, specId) {
  const common = git(repoRoot, ["rev-parse", "--git-common-dir"]);
  const gitDirectory = isAbsolute(common) ? common : resolve(repoRoot, common);
  return join(gitDirectory, "ai-framework-evidence", `${specId}.jsonl`);
}

export function readEvidenceLedger(repoRoot, specId) {
  const path = evidenceLedgerPath(repoRoot, specId);
  if (!existsSync(path)) return [];
  const records = readFileSync(path, "utf8").split("\n").filter(Boolean).map((line) => JSON.parse(line));
  let previous = null;
  for (const record of records) {
    if (record.previous_hash !== previous) throw new Error(`Evidence ledger hash chain is invalid for ${specId}`);
    const { record_hash, ...unsigned } = record;
    if (record_hash !== digest(JSON.stringify(unsigned))) throw new Error(`Evidence ledger record is corrupt for ${specId}`);
    previous = record_hash;
  }
  return records;
}

export function appendEvidence(repoRoot, specId, candidateSha, type, payload = {}, now = new Date().toISOString()) {
  const currentHead = git(repoRoot, ["rev-parse", "HEAD"]);
  if (currentHead !== candidateSha) throw new Error(`Frozen candidate mismatch: current PR HEAD ${currentHead} != candidate ${candidateSha}`);
  if (git(repoRoot, ["status", "--porcelain", "--untracked-files=no"])) throw new Error("Tracked mutation is forbidden after candidate freeze");
  const records = readEvidenceLedger(repoRoot, specId);
  const existingCandidate = records[0]?.candidate_sha;
  if (existingCandidate && existingCandidate !== candidateSha) throw new Error(`Evidence ledger is already bound to candidate ${existingCandidate}`);
  const unsigned = {
    id: randomUUID(),
    timestamp: now,
    type,
    spec_id: specId,
    candidate_sha: candidateSha,
    previous_hash: records.at(-1)?.record_hash ?? null,
    payload,
  };
  const record = { ...unsigned, record_hash: digest(JSON.stringify(unsigned)) };
  const path = evidenceLedgerPath(repoRoot, specId);
  mkdirSync(dirname(path), { recursive: true });
  appendFileSync(path, `${JSON.stringify(record)}\n`, { mode: 0o600 });
  return record;
}

export function freezeCandidate(repoRoot, state, reviewTaskId, now) {
  if (state.lifecycle !== "REVIEW") throw new Error("Final candidate can only freeze in REVIEW");
  const candidateSha = git(repoRoot, ["rev-parse", "HEAD"]);
  const existing = readEvidenceLedger(repoRoot, state.spec_id);
  if (existing.length) {
    if (existing[0].candidate_sha !== candidateSha) throw new Error(`Existing candidate ${existing[0].candidate_sha} differs from HEAD ${candidateSha}`);
    return { candidate_sha: candidateSha, ledger: existing };
  }
  appendEvidence(repoRoot, state.spec_id, candidateSha, "FINAL_CANDIDATE_FROZEN", {
    lifecycle: state.lifecycle,
    semantic_input_digest: state.semantic_input_digest,
    review_task: reviewTaskId,
    provider_calls_before_freeze: state.provider_calls,
  }, now);
  return { candidate_sha: candidateSha, ledger: readEvidenceLedger(repoRoot, state.spec_id) };
}

export function candidateEvidence(repoRoot, specId) {
  const records = readEvidenceLedger(repoRoot, specId);
  if (!records.length) return null;
  return { candidate_sha: records[0].candidate_sha, records };
}

function latest(records, type) {
  return records.findLast((record) => record.type === type)?.payload ?? null;
}

export function recordCandidateCi(repoRoot, specId, { head_sha, result, url = null, check_suite_id = null }) {
  const evidence = candidateEvidence(repoRoot, specId);
  if (!evidence) throw new Error("Final candidate must be frozen before CI evidence");
  if (head_sha !== evidence.candidate_sha || result !== "PASS") throw new Error("CI PASS must bind to the frozen candidate SHA");
  return appendEvidence(repoRoot, specId, evidence.candidate_sha, "CI", { head_sha, result, url, check_suite_id });
}

export function recordCandidateHumanApproval(repoRoot, specId, { current_pr_head, actor, authority, decision = "APPROVED", review_id = null }) {
  const evidence = candidateEvidence(repoRoot, specId);
  if (!evidence) throw new Error("Final candidate is not frozen");
  const ci = latest(evidence.records, "CI");
  const independent_review = latest(evidence.records, "INDEPENDENT_REVIEW");
  const approval = recordHumanApprovalEvidence({ candidate_sha: evidence.candidate_sha, current_pr_head, ci, independent_review, actor, authority, decision });
  return appendEvidence(repoRoot, specId, evidence.candidate_sha, "HUMAN_APPROVAL", { ...approval, review_id });
}

export function recordCandidateReadyForMerge(repoRoot, specId, { current_pr_head, pr }) {
  const evidence = candidateEvidence(repoRoot, specId);
  if (!evidence) throw new Error("Final candidate is not frozen");
  const ci = latest(evidence.records, "CI");
  const independent_review = latest(evidence.records, "INDEPENDENT_REVIEW");
  const human_approval = latest(evidence.records, "HUMAN_APPROVAL");
  const readiness = readyForMergeEvidence({ candidate_sha: evidence.candidate_sha, current_pr_head, ci, independent_review, human_approval });
  return appendEvidence(repoRoot, specId, evidence.candidate_sha, "READY_FOR_MERGE", { ...readiness, pr });
}

export function verifyCandidateStatus(repoRoot, specId, currentPrHead) {
  const evidence = candidateEvidence(repoRoot, specId);
  if (!evidence) throw new Error("Final candidate is not frozen");
  const ci = latest(evidence.records, "CI");
  const independent_review = latest(evidence.records, "INDEPENDENT_REVIEW");
  verifyFinalCandidate({ current_pr_head: currentPrHead, candidate_sha: evidence.candidate_sha, ci, independent_review });
  return {
    candidate_sha: evidence.candidate_sha,
    ci,
    independent_review,
    human_approval: latest(evidence.records, "HUMAN_APPROVAL"),
    ready_for_merge: latest(evidence.records, "READY_FOR_MERGE"),
    done: latest(evidence.records, "DONE"),
    provider_calls: evidence.records.filter((record) => record.type === "PROVIDER_CALL").map((record) => record.payload),
  };
}

export function recordCandidateDone(repoRoot, specId, { merged_head_sha, merge_sha, originMainContainsMerge, pr, actor }) {
  const evidence = candidateEvidence(repoRoot, specId);
  if (!evidence || !latest(evidence.records, "READY_FOR_MERGE")) throw new Error("READY_FOR_MERGE evidence is required before DONE");
  const closure = verifyExactCandidateMerge({ candidate_sha: evidence.candidate_sha, merged_head_sha, merge_sha, originMainContainsMerge });
  // After merge the feature branch still points at the immutable candidate, so this append remains SHA-safe.
  return appendEvidence(repoRoot, specId, evidence.candidate_sha, "DONE", { ...closure, pr, actor });
}
