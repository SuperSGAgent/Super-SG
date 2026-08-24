import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

export const substantiveRegressionIds = Object.freeze([
  "INV-007",
  "SCN-004",
  "INV-013",
  "SCN-011",
  "INV-014",
]);

export function substantiveRegressionGate({ candidateSha, results }) {
  const missing = substantiveRegressionIds.filter((id) => results?.[id] !== "RED");
  return {
    status: missing.length === 0 ? "RED" : "BLOCKED",
    candidate_sha: candidateSha,
    required: [...substantiveRegressionIds],
    missing,
  };
}

export function requireRedRegressionGate(gate, candidateSha) {
  if (gate?.status !== "RED" || gate.candidate_sha !== candidateSha || gate.missing?.length) {
    throw new Error("Semantic repair is blocked until every substantive review defect has a candidate-bound RED regression gate");
  }
  return true;
}

export function executionAccounting(records = []) {
  return records.reduce((counts, record) => {
    if (record.provider_attempt) counts.provider_attempts += 1;
    if (record.runtime_recovery) counts.runtime_recoveries += 1;
    if (record.semantic_repair_cycle) counts.semantic_repair_cycles += 1;
    return counts;
  }, { provider_attempts: 0, runtime_recoveries: 0, semantic_repair_cycles: 0 });
}

export function oldCandidateRegressionSnapshot(repoRoot, candidateSha) {
  const fixturePath = join(repoRoot, ".ai", "fixtures", "spec009-old-candidate-red.json");
  if (!existsSync(fixturePath)) throw new Error("SPEC-009 RED regression fixture is missing");
  const fixture = JSON.parse(readFileSync(fixturePath, "utf8"));
  if (fixture.candidate_sha !== candidateSha) throw new Error("SPEC-009 RED regression fixture candidate mismatch");
  if (fixture.results && Object.keys(fixture.results).length === substantiveRegressionIds.length) {
    return substantiveRegressionGate({ candidateSha, results: fixture.results });
  }
  const source = execFileSync("git", ["show", `${candidateSha}:apps/web/src/lib/listing-evaluation.ts`], { cwd: repoRoot, encoding: "utf8" });
  const component = execFileSync("git", ["show", `${candidateSha}:apps/web/src/components/listing-results.tsx`], { cwd: repoRoot, encoding: "utf8" });
  const results = {
    "INV-007": /const hasMissing = listing\.missingFields\.length > 0/.test(source) && !/constraintEvals\.some\([^)]*status === ["']missing/.test(source) ? "RED" : "GREEN",
    "SCN-004": /const hasMissing = listing\.missingFields\.length > 0/.test(source) && !/constraintEvals\.some\([^)]*status === ["']missing/.test(source) ? "RED" : "GREEN",
    "INV-013": /const summary: ResultsSummary/.test(component) && /allEvaluations/.test(component) ? "RED" : "GREEN",
    "SCN-011": /demoState === ["']no-viable["']/.test(component) && !/noViableListings/.test(component) ? "RED" : "GREEN",
    "INV-014": /summary\.viable/.test(component) && /No viable listings found/.test(component) && !/viable=0|viable count is zero/i.test(component) ? "RED" : "GREEN",
  };
  return substantiveRegressionGate({ candidateSha, results });
}
