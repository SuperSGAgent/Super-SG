import { createHash, randomUUID } from "node:crypto";
import { execFileSync } from "node:child_process";
import { appendFileSync, chmodSync, existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { dirname, isAbsolute, join, resolve } from "node:path";
import { recordHumanApprovalEvidence, readyForMergeEvidence, verifyExactCandidateMerge, verifyFinalCandidate } from "./lean-framework.mjs";

function git(repoRoot, args) {
  return execFileSync("git", args, { cwd: repoRoot, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] }).trim();
}

function gitRaw(repoRoot, args) {
  return execFileSync("git", args, { cwd: repoRoot, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] });
}

function digest(value) {
  return createHash("sha256").update(value).digest("hex");
}

function rawResponseContainsCredential(raw) {
  return /(?:authorization\s*:\s*bearer\s+|x-ai-api-key|xai_api_key|api[_-]?key\s*[:=]|sk-[A-Za-z0-9_-]{16,})/i.test(raw);
}

export function persistReviewerRawResponse(repoRoot, {
  specId,
  task,
  provider,
  model = null,
  invocationId = null,
  timestamp = new Date().toISOString(),
  candidateSha,
  packageDigest,
  rawResponse,
} = {}) {
  if (!specId || !task || !provider || !candidateSha || !packageDigest) throw new Error("Reviewer raw evidence requires spec, task, provider, candidate, and package binding");
  if (typeof rawResponse !== "string" || rawResponse.length === 0) throw new Error("REVIEW_TRANSPORT_FAILURE: provider returned no raw response");
  if (rawResponseContainsCredential(rawResponse)) throw new Error("REVIEW_TRANSPORT_FAILURE: raw response appears to contain credentials");
  const rawDigest = digest(rawResponse);
  const evidenceRoot = join(resolve(repoRoot, git(repoRoot, ["rev-parse", "--git-common-dir"])), "ai-framework-evidence", "reviewer-raw", specId, task);
  mkdirSync(evidenceRoot, { recursive: true });
  const evidenceId = randomUUID();
  const rawPath = join(evidenceRoot, `${evidenceId}.raw`);
  const metadataPath = join(evidenceRoot, `${evidenceId}.json`);
  const metadata = {
    evidence_id: evidenceId,
    provider,
    model,
    invocation_id: invocationId,
    timestamp,
    candidate_sha: candidateSha,
    evidence_package_digest: packageDigest,
    raw_response_digest: rawDigest,
    raw_response_path: rawPath,
  };
  writeFileSync(rawPath, rawResponse, { flag: "wx", mode: 0o444 });
  chmodSync(rawPath, 0o444);
  writeFileSync(metadataPath, `${JSON.stringify(metadata, null, 2)}\n`, { flag: "wx", mode: 0o444 });
  chmodSync(metadataPath, 0o444);
  return { ...metadata, metadata_path: metadataPath };
}

export function createReviewEvidencePackage(repoRoot, state, { candidateSha, validationResults = [] } = {}) {
  if (!candidateSha) throw new Error("Review evidence package requires an exact candidate SHA");
  const head = git(repoRoot, ["rev-parse", "HEAD"]);
  if (head !== candidateSha) throw new Error(`Review evidence package candidate mismatch: HEAD ${head} != ${candidateSha}`);
  const parentLine = git(repoRoot, ["rev-list", "--parents", "-n", "1", candidateSha]);
  const parent = parentLine.split(/\s+/)[1] ?? null;
  const boundBase = candidateEvidence(repoRoot, state.spec_id)?.records.findLast((record) => ["FINAL_CANDIDATE_FROZEN", "CANDIDATE_SUCCESSOR"].includes(record.type) && record.candidate_sha === candidateSha)?.payload?.base_sha;
  const baseSha = boundBase ?? (() => {
    try { return git(repoRoot, ["merge-base", candidateSha, "origin/main"]); } catch { return parent; }
  })();
  const effectiveBaseSha = baseSha ?? candidateSha;
  const changedFiles = git(repoRoot, ["diff", "--name-only", effectiveBaseSha, candidateSha]).split("\n").filter(Boolean).sort();
  const exactDiff = gitRaw(repoRoot, ["diff", "--binary", effectiveBaseSha, candidateSha]);
  const candidateFiles = Object.fromEntries(changedFiles.map((path) => [path, gitRaw(repoRoot, ["show", `${candidateSha}:${path}`])]));
  const manifest = state.contract_freeze?.manifest ?? {};
  const evidence = candidateEvidence(repoRoot, state.spec_id);
  const packageData = {
    package_version: 1,
    spec_id: state.spec_id,
    exact_candidate_sha: candidateSha,
    base_sha: effectiveBaseSha,
    changed_files: changedFiles,
    exact_diff: exactDiff,
    candidate_files: candidateFiles,
    frozen_invariants: manifest.invariants ?? [],
    frozen_scenarios: manifest.scenarios ?? [],
    validation_results: validationResults.length ? validationResults : (evidence?.records ?? []).filter((record) => ["VALIDATION", "QUALIFICATION", "CI"].includes(record.type)),
  };
  const packageDigest = digest(JSON.stringify(packageData));
  const packageValue = { ...packageData, package_digest: packageDigest };
  const common = git(repoRoot, ["rev-parse", "--git-common-dir"]);
  const gitDirectory = isAbsolute(common) ? common : resolve(repoRoot, common);
  const packagePath = join(gitDirectory, "ai-framework-evidence", "review-packages", state.spec_id, `${candidateSha}.json`);
  mkdirSync(dirname(packagePath), { recursive: true });
  if (existsSync(packagePath)) {
    const existing = JSON.parse(readFileSync(packagePath, "utf8"));
    const { package_digest: existingDigest, ...existingUnsigned } = existing;
    if (existingDigest !== digest(JSON.stringify(existingUnsigned))) throw new Error("Existing review evidence package is corrupt");
    if (existing.exact_candidate_sha !== candidateSha) throw new Error("Existing review evidence package is bound to a different candidate");
    return { path: packagePath, digest: existingDigest, package: existing };
  } else {
    writeFileSync(packagePath, `${JSON.stringify(packageValue, null, 2)}\n`, { mode: 0o444 });
    chmodSync(packagePath, 0o444);
  }
  return { path: packagePath, digest: packageDigest, package: packageValue };
}

export function prepareReviewEvidenceTransport(reviewPackage, { candidateSha, maxPayloadBytes } = {}) {
  const blocked = (message) => {
    throw new Error(`BLOCKED_EVIDENCE_TRANSPORT: ${message}`);
  };
  if (!reviewPackage?.path || !reviewPackage?.digest) blocked("verified immutable package path and digest are required");
  if (!candidateSha) blocked("canonical candidate SHA is required");
  if (!Number.isSafeInteger(maxPayloadBytes) || maxPayloadBytes <= 0) blocked("a positive provider payload byte limit is required");
  let metadata;
  try {
    metadata = statSync(reviewPackage.path);
  } catch (error) {
    blocked(`source package is inaccessible: ${error.message}`);
  }
  if (metadata.mode & 0o222) blocked("source package is writable");
  let packaged;
  try {
    packaged = JSON.parse(readFileSync(reviewPackage.path, "utf8"));
  } catch (error) {
    blocked(`source package is inaccessible or invalid JSON: ${error.message}`);
  }
  const { package_digest: embeddedDigest, ...unsigned } = packaged;
  const verifiedDigest = digest(JSON.stringify(unsigned));
  if (embeddedDigest !== verifiedDigest || reviewPackage.digest !== verifiedDigest) blocked("source package digest verification failed");
  if (packaged.exact_candidate_sha !== candidateSha) blocked("source package candidate SHA differs from the canonical candidate");
  const serialized = JSON.stringify(packaged);
  const payloadBytes = Buffer.byteLength(serialized, "utf8");
  if (payloadBytes > maxPayloadBytes) blocked(`complete package is ${payloadBytes} bytes, exceeding provider limit ${maxPayloadBytes}; truncation is forbidden`);
  return {
    candidate_sha: candidateSha,
    package_digest: verifiedDigest,
    payload: serialized,
    payload_bytes: payloadBytes,
    transport: "inline_verified_json",
  };
}

export function historicalReviewRetryEligibility({ records = [], candidateSha, reviewer, authorization }) {
  const eligibleCandidates = new Set([candidateSha]);
  let cursor = candidateSha;
  while (cursor) {
    const successor = [...records].reverse().find((record) =>
      record.type === "CANDIDATE_SUCCESSOR"
        && record.candidate_sha === cursor
        && record.payload?.successor_sha === cursor
    );
    const predecessor = successor?.payload?.predecessor_sha;
    if (!predecessor || eligibleCandidates.has(predecessor)) break;
    eligibleCandidates.add(predecessor);
    cursor = predecessor;
  }
  const prior = [...records].reverse().find((record) =>
    record.type === "INDEPENDENT_REVIEW"
      && record.payload?.result === "BLOCKED_UNVERIFIABLE"
      && eligibleCandidates.has(record.payload?.head_sha)
  );
  const retryAlreadyUsed = records.some((record) => record.type === "REVIEW_RETRY_AUTHORIZED");
  const failures = [];
  if (!prior) failures.push("no prior BLOCKED_UNVERIFIABLE review");
  if (prior && !eligibleCandidates.has(prior.payload.head_sha)) failures.push("prior review is outside the recorded candidate successor lineage");
  if (prior && prior.payload.provider !== reviewer) failures.push("resolved reviewer differs from prior reviewer");
  if (retryAlreadyUsed) failures.push("evidence-only re-review already used");
  if (!authorization?.approved || !authorization?.actor || !authorization?.reason) failures.push("explicit Human re-review authorization is required");
  return { eligible: failures.length === 0, failures, prior_review: prior?.payload ?? null };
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
  const existingCandidate = candidateEvidence(repoRoot, specId)?.candidate_sha;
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
  const evidence = candidateEvidence(repoRoot, state.spec_id);
  if (evidence) {
    if (evidence.candidate_sha !== candidateSha) throw new Error(`Existing candidate ${evidence.candidate_sha} differs from HEAD ${candidateSha}`);
    return { candidate_sha: candidateSha, ledger: evidence.records };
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
  const active = [...records].reverse().find((record) => ["FINAL_CANDIDATE_FROZEN", "CANDIDATE_SUCCESSOR"].includes(record.type));
  return { candidate_sha: active?.candidate_sha ?? records[0].candidate_sha, base_sha: active?.payload?.base_sha ?? null, records };
}

export function recordCandidateSuccessor(repoRoot, specId, { predecessor_sha, successor_sha, base_sha, reason }) {
  const currentHead = git(repoRoot, ["rev-parse", "HEAD"]);
  if (!predecessor_sha || !successor_sha || !reason) throw new Error("Candidate successor requires predecessor, successor, and reason");
  if (currentHead !== successor_sha) throw new Error(`Candidate successor HEAD mismatch: ${currentHead} != ${successor_sha}`);
  if (base_sha && git(repoRoot, ["merge-base", "--is-ancestor", base_sha, successor_sha]) !== "") throw new Error("Candidate successor base is not an ancestor");
  if (git(repoRoot, ["status", "--porcelain", "--untracked-files=no"])) throw new Error("Tracked mutation is forbidden while recording candidate successor");
  const records = readEvidenceLedger(repoRoot, specId);
  const active = candidateEvidence(repoRoot, specId);
  if (!active || active.candidate_sha !== predecessor_sha) throw new Error(`Candidate successor predecessor mismatch: active ${active?.candidate_sha ?? "none"} != ${predecessor_sha}`);
  const unsigned = {
    id: randomUUID(),
    timestamp: new Date().toISOString(),
    type: "CANDIDATE_SUCCESSOR",
    spec_id: specId,
    candidate_sha: successor_sha,
    previous_hash: records.at(-1)?.record_hash ?? null,
    payload: { predecessor_sha, successor_sha, ...(base_sha ? { base_sha } : {}), reason },
  };
  const record = { ...unsigned, record_hash: digest(JSON.stringify(unsigned)) };
  appendFileSync(evidenceLedgerPath(repoRoot, specId), `${JSON.stringify(record)}\n`, { mode: 0o600 });
  return record;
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
