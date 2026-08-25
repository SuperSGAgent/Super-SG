import { createHash } from "node:crypto";
import { existsSync, readFileSync, writeFileSync } from "node:fs";

export function qualificationKey({ frameworkSha, configDigest, validatorVersion = "1" }) {
  if (!frameworkSha || !configDigest || !validatorVersion) throw new Error("Qualification attestation requires framework SHA, config digest, and validator version");
  return createHash("sha256").update(JSON.stringify({ frameworkSha, configDigest, validatorVersion })).digest("hex");
}

export function reusableQualification(attestation, binding) {
  return Boolean(attestation?.result === "PASS" && attestation.key === qualificationKey(binding));
}

export function readQualificationAttestation(path, binding) {
  if (!existsSync(path)) return { reusable: false, reason: "missing" };
  let attestation;
  try { attestation = JSON.parse(readFileSync(path, "utf8")); } catch { return { reusable: false, reason: "invalid" }; }
  return { reusable: reusableQualification(attestation, binding), reason: reusableQualification(attestation, binding) ? "unchanged" : "binding_changed", attestation };
}

export function writeQualificationAttestation(path, binding, result = "PASS", recordedAt = new Date().toISOString()) {
  if (result !== "PASS") throw new Error("Only PASS qualification attestations may be reused");
  const attestation = { version: 1, key: qualificationKey(binding), result, recorded_at: recordedAt, ...binding };
  writeFileSync(path, `${JSON.stringify(attestation, null, 2)}\n`, { mode: 0o600 });
  return attestation;
}

export async function runParallelChecks(checks, { concurrency = 6 } = {}) {
  if (!Array.isArray(checks) || checks.some((check) => typeof check?.run !== "function")) throw new Error("Checks must provide run functions");
  const limit = Math.max(1, Math.min(concurrency, checks.length || 1));
  const results = new Array(checks.length);
  let cursor = 0;
  async function worker() {
    while (true) {
      const index = cursor++;
      if (index >= checks.length) return;
      results[index] = await checks[index].run();
    }
  }
  await Promise.all(Array.from({ length: limit }, worker));
  return results;
}

export function protocolRetryAllowed(previousInvalidAttempts, maxRetries = 1) {
  return previousInvalidAttempts < maxRetries;
}

export function candidateCheckPlan({ candidateSha, risk = "R2", checks = ["ruff", "tests", "frontend", "security", "framework", "contract-traceability"] }) {
  if (!candidateSha) throw new Error("Candidate SHA is required");
  return {
    candidate_sha: candidateSha,
    deterministic_checks: [...checks],
    review_provider: risk === "R3" ? "qwen" : "codex",
    parallel_groups: ["deterministic_checks", "ci_and_independent_review"],
  };
}
