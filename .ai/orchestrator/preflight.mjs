import { existsSync } from "node:fs";
import { join } from "node:path";
import { validateChangedPaths } from "./policy.mjs";

function add(blockers, code, message) {
  blockers.push({ code, message });
}

export function collectPreflightBlockers({
  requiredFrameworkCommits = [],
  mergedFrameworkCommits = [],
  frameworkBinding = {},
  expectedBinding = {},
  runtimeQualification,
  requireRuntimeQualification = true,
  route,
  authenticated,
  budgetRemaining,
  worktreeReady,
  dependenciesReady,
  servicesReady,
  task,
  targetPaths = [],
  scopePaths = [],
  repoRoot = ".",
  validationCommands = [],
  availableCommands = [],
  candidateIntegrationReady = true,
  humanApprovals = {},
} = {}) {
  const blockers = [];
  const merged = new Set(mergedFrameworkCommits);
  for (const commit of requiredFrameworkCommits) {
    if (!merged.has(commit)) add(blockers, "FRAMEWORK_NOT_MERGED", `required Framework commit is not merged into origin/main: ${commit}`);
  }
  for (const [key, expected] of Object.entries(expectedBinding)) {
    if (expected !== undefined && frameworkBinding[key] !== expected) add(blockers, "FRAMEWORK_BINDING_MISMATCH", `${key} binding mismatch: expected ${expected}, got ${frameworkBinding[key] ?? "unset"}`);
  }
  if (requireRuntimeQualification && runtimeQualification?.runtime_qualification_result !== "PASS") add(blockers, "RUNTIME_NOT_QUALIFIED", "provider runtime qualification did not PASS");
  if (!route) add(blockers, "ROUTE_MISSING", "provider route missing");
  if (!authenticated) add(blockers, "PROVIDER_AUTH_UNAVAILABLE", "provider authentication unavailable");
  if (!(budgetRemaining > 0)) add(blockers, "PROVIDER_BUDGET_EXHAUSTED", "provider budget exhausted");
  if (!worktreeReady) add(blockers, "WORKTREE_UNAVAILABLE", "isolated worktree unavailable");
  if (!dependenciesReady) add(blockers, "DEPENDENCIES_UNAVAILABLE", "task dependencies are not integrated");
  if (!servicesReady) add(blockers, "SERVICES_UNAVAILABLE", "required services unavailable");

  const allowed = [...(task?.scope?.allowed ?? []), ...(task?.scope?.generated ?? [])];
  if (!allowed.length) add(blockers, "SCOPE_EMPTY", `${task?.id ?? "task"} has no allowed scope`);
  if (scopePaths.length && task && !validateChangedPaths(task, scopePaths).ok) {
    add(blockers, "SCOPE_CONFLICT", "required target paths conflict with the task scope");
  }
  for (const path of targetPaths) {
    if (!existsSync(join(repoRoot, path))) add(blockers, "TARGET_MISSING", `required target path is missing: ${path}`);
  }
  for (const command of validationCommands) {
    if (!availableCommands.includes(command)) add(blockers, "VALIDATION_COMMAND_UNAVAILABLE", `required validation command is unavailable: ${command}`);
  }
  if (!candidateIntegrationReady) add(blockers, "CANDIDATE_INTEGRATION_UNAVAILABLE", "candidate integration prerequisites are not satisfied");
  for (const [approval, approved] of Object.entries(humanApprovals)) {
    if (!approved) add(blockers, "HUMAN_APPROVAL_MISSING", `required Human approval is missing: ${approval}`);
  }
  return { ok: blockers.length === 0, blockers };
}
