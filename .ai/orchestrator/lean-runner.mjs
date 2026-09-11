import { execFileSync } from "node:child_process";
import { closeSync, existsSync, mkdirSync, openSync, readFileSync, renameSync, unlinkSync, writeFileSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { createAdapters, parseIndependentReview } from "./adapters.mjs";
import { appendEvent, boundedEvidenceText, providerAttemptCount, recordProviderCall, routeReviewerForRisk, transitionLean } from "./lean-framework.mjs";
import { appendEvidence, candidateEvidence, createReviewEvidencePackage, freezeCandidate, historicalReviewRetryEligibility, persistReviewerRawResponse, prepareReviewEvidenceTransport } from "./lean-evidence.mjs";
import { validateChangedPaths } from "./policy.mjs";
import { candidateCheckPlan, protocolRetryAllowed } from "./throughput.mjs";
import { classifyRuntimeFailure } from "./runtime-qualification.mjs";
import { collectPreflightBlockers } from "./preflight.mjs";

function command(name, args, cwd) {
  return execFileSync(name, args, { cwd, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], timeout: 30_000, env: process.env }).trim();
}

function atomicJson(path, value) {
  const temporary = `${path}.${process.pid}.${Date.now()}.tmp`;
  writeFileSync(temporary, `${JSON.stringify(value, null, 2)}\n`, { mode: 0o600 });
  renameSync(temporary, path);
}

function changedPaths(worktree) {
  return [
    ...command("git", ["diff", "--name-only"], worktree).split("\n"),
    ...command("git", ["ls-files", "--others", "--exclude-standard"], worktree).split("\n"),
  ].filter(Boolean).sort();
}

function latestMatching(items, predicate) {
  return [...(items ?? [])].reverse().find(predicate) ?? null;
}

export function acceptedReviewForCandidate(records, taskId, candidateSha) {
  return [...(records ?? [])].reverse().find((record) =>
    record.type === "INDEPENDENT_REVIEW"
      && record.candidate_sha === candidateSha
      && record.payload?.task === taskId
      && record.payload?.result === "PASS"
      && record.payload?.head_sha === candidateSha
  ) ?? null;
}

export function reviewAttemptLimit(baseLimit, evidenceRetryAuthorized = false) {
  if (!Number.isSafeInteger(baseLimit) || baseLimit < 1) throw new Error("Review attempt limit must be a positive integer");
  return baseLimit + (evidenceRetryAuthorized ? 1 : 0);
}

export function assertIndependentReviewer(state, reviewerProvider) {
  const candidateImplementers = new Set((state.provider_calls ?? [])
    .filter((event) => event.billable_dispatch && event.role !== "reviewer")
    .map((event) => event.provider));
  if (candidateImplementers.has(reviewerProvider)) throw new Error(`Independent reviewer ${reviewerProvider} also implemented the candidate`);
  return true;
}

export function reviewerProviderForTask(task, models, config) {
  const normal = config.default_independent_reviewer ?? models.role_router.reviewer?.primary ?? "grok";
  const escalation = config.escalation_reviewer ?? models.role_router.escalation_reviewer?.primary ?? "qwen";
  return routeReviewerForRisk(task.risk, { normal, escalation });
}

export function resolveReviewerForCandidate(task, models, config, state) {
  const original = reviewerProviderForTask(task, models, config);
  const implementers = new Set((state?.provider_calls ?? [])
    .filter((event) => event.billable_dispatch && event.role !== "reviewer")
    .map((event) => event.provider));
  if (!implementers.has(original)) return { provider: original, original, substitution: null };
  const escalation = config.escalation_reviewer ?? models.role_router.escalation_reviewer?.primary;
  if (!escalation || implementers.has(escalation)) throw new Error(`No independent reviewer available after ${original} implemented the candidate`);
  return {
    provider: escalation,
    original,
    substitution: {
      original_reviewer: original,
      actual_implementer: original,
      substitution_reason: "normal reviewer provider implemented the candidate via bounded fallback",
      resolved_reviewer: escalation,
    },
  };
}

function reviewerSubstitutionFromLedger(record, taskId) {
  const payload = record?.payload ?? record;
  if (payload?.task !== taskId) return null;
  if (record?.type === "REVIEWER_ROUTE_SUBSTITUTED") return payload;
  return payload?.reviewer_substitution ?? null;
}

function sameReviewerSubstitution(actual, expected) {
  return ["original_reviewer", "actual_implementer", "substitution_reason", "resolved_reviewer"]
    .every((field) => actual?.[field] === expected?.[field]);
}

export function reconcileReviewerSubstitutionEvidence(state, taskId, expected, { candidateFrozen = false, ledgerRecords = [] } = {}) {
  if (!expected) return { state, changed: false, reused: false };
  const stateEvidence = (state.events ?? [])
    .filter((event) => event.type === "REVIEWER_ROUTE_SUBSTITUTED" && event.task === taskId);
  const ledgerEvidence = (ledgerRecords ?? [])
    .map((record) => reviewerSubstitutionFromLedger(record, taskId))
    .filter(Boolean);
  const existing = [...stateEvidence, ...ledgerEvidence];
  if (existing.some((evidence) => !sameReviewerSubstitution(evidence, expected))) {
    throw new Error(`Reviewer substitution evidence conflicts with resolved route for ${taskId}`);
  }
  if (existing.length) return { state, changed: false, reused: true };
  if (candidateFrozen) {
    throw new Error(`Frozen candidate is missing reviewer substitution evidence for ${taskId}; tracked backfill is forbidden`);
  }
  return {
    state: appendEvent(state, { type: "REVIEWER_ROUTE_SUBSTITUTED", task: taskId, ...expected }),
    changed: true,
    reused: false,
  };
}

export function buildRepairContext(state, task, attempt) {
  if (task.role.primary === "reviewer" || attempt <= 0) return null;
  const request = latestMatching(state.evidence?.repair_requests, (item) => item.task === task.id);
  const previousResult = latestMatching(
    state.provider_calls,
    (item) => item.task === task.id && item.attempt < attempt && !item.billable_dispatch && item.accepted_result,
  );
  const blockedEvent = latestMatching(state.events, (item) => item.type === "PIPELINE_EXECUTION_BLOCKED");
  const blockerSummary = state.current_blocker?.message ?? request?.reason ?? blockedEvent?.message ?? "Previous BUILD attempt did not satisfy the required validation.";
  const failingCheck = request?.failing_validation ?? request?.check ?? request?.reason ?? blockerSummary;
  return {
    attempt,
    previous_attempt_result: previousResult?.accepted_result ?? (blockedEvent ? "BLOCKED" : "FAILED_OR_INCOMPLETE"),
    failing_validation_or_check: failingCheck,
    blocker_summary: blockerSummary,
    repair_objective: request?.objective ?? `Resolve the persisted blocker for ${task.id} and make the required validation pass.`,
    allowed_scope: [...task.scope.allowed, ...(task.scope.generated ?? [])],
  };
}

export async function qualifyBuildProvider({ adapter, task, provider, hooks = {} }) {
  if (hooks.qualifyRuntime) return await hooks.qualifyRuntime({ adapter, task, provider });
  if (typeof adapter.qualifyRuntime === "function") return await adapter.qualifyRuntime(task);
  return {
    provider,
    runtime_qualification_result: "PASS",
    qualification_mode: "simulated-test-adapter",
    session_turns_used: null,
    tool_calls_used: null,
  };
}

export function inspectRunnerLock(lockPath) {
  if (!existsSync(lockPath)) return { exists: false, live: false, metadata: null };
  let metadata = null;
  try { metadata = JSON.parse(readFileSync(lockPath, "utf8")); } catch {}
  const pid = Number(metadata?.pid);
  let live = false;
  if (Number.isInteger(pid) && pid > 0) {
    try { process.kill(pid, 0); live = true; } catch (error) { live = error.code === "EPERM"; }
  }
  return { exists: true, live, metadata };
}

export function acquireRunnerLock(lockPath, featureId, { recoverOrphan = false, state, persist } = {}) {
  const existing = inspectRunnerLock(lockPath);
  if (existing.exists) {
    if (existing.live) throw new Error(`Another Lean runner is active for ${featureId} (pid ${existing.metadata?.pid ?? "unknown"})`);
    if (!recoverOrphan) throw new Error(`Stale Lean runner lock for ${featureId}; explicit orphan recovery is required`);
    const stalePath = `${lockPath}.stale.${Date.now()}`;
    renameSync(lockPath, stalePath);
    if (state && persist) {
      const pending = (state.provider_calls ?? []).filter((call) => call.billable_dispatch && call.accepted_result === "PENDING").map((call) => ({ task: call.task, provider: call.provider, attempt: call.attempt }));
      state = appendEvent(state, { type: "STALE_RUNNER_LOCK_RECOVERED", feature: featureId, stale_lock: stalePath, prior_lock: existing.metadata, pending_dispatches: pending });
      persist(state);
    }
  }
  const lock = openSync(lockPath, "wx");
  writeFileSync(lockPath, JSON.stringify({ pid: process.pid, feature_id: featureId, acquired_at: new Date().toISOString() }) + "\n");
  return { lock, recovered: existing.exists };
}

export function taskPrompt(task, loaded, state, repoRoot, attempt = 0, reviewPayload = null) {
  const spec = readFileSync(join(repoRoot, loaded.document.feature.spec), "utf8");
  const plan = readFileSync(join(repoRoot, loaded.document.feature.plan), "utf8");
  const scope = state.contract_freeze.manifest;
  const common = [
    `Execute ${task.id}: ${task.title}.`,
    `Frozen semantic input: ${state.semantic_input_digest}.`,
    `Invariants: ${scope.invariants.join(", ")}.`,
    `Scenarios: ${scope.scenarios.join(", ")}.`,
    `Allowed paths: ${[...task.scope.allowed, ...(task.scope.generated ?? [])].join(", ")}.`,
    `Forbidden paths: ${task.scope.forbidden.join(", ")}.`,
    `SPEC:\n${spec}`,
    `PLAN:\n${plan}`,
  ];
  if (task.role.primary === "reviewer") {
    common.splice(1, 0,
      "Perform one independent read-only review of the exact current HEAD. Do not edit files or run shell commands.",
      "Review the immutable Review Evidence Package supplied below; do not require shell or source access. Return JSON only with result, summary, blocking_findings, optional_suggestions. result must be PASS, REJECT, or BLOCKED_UNVERIFIABLE. Use REJECT only for a substantive invariant/scenario failure; use BLOCKED_UNVERIFIABLE only when required evidence is insufficient or inaccessible. Keep blocking findings separate from optional suggestions.",
      ...(reviewPayload ? [
        `Review Evidence Package digest: ${reviewPayload.package_digest}. Transport: ${reviewPayload.transport}. Bytes: ${reviewPayload.payload_bytes}.`,
        "The complete verified package is embedded below. Do not use a local filesystem path or request repository/worktree access.",
        `<review_evidence_package_json>${reviewPayload.payload}</review_evidence_package_json>`,
      ] : []),
    );
  } else {
    common.splice(1, 0, "Implement only this frozen contract. Do not commit, push, merge, or edit outside task scope. Run relevant deterministic tests.");
    if (task.id === "BUILD-002") common.splice(2, 0, [
      "FOCUSED BUILD-002 EXECUTION POLICY:",
      "Authoritative file map (complete; use as primary context): apps/web/src/components/listing-results.tsx; apps/web/src/app/saved/page.tsx; apps/web/src/components/saved/**; apps/web/src/lib/search-api.ts; apps/web/src/lib/listing-types.ts; apps/web/src/lib/listing-results.ts; apps/web/src/**/shortlist*.*; apps/web/src/**/__tests__/**.",
      "Do not use broad repository scans or directory listing. Do not re-list unchanged directories or reread unchanged files. Inspect only files in the authoritative map and only when required to implement BUILD-002.",
      "Move to implementation after the minimum dependency reads. Implement only Results shortlist actions, Saved page/components, shortlist API client integration, related frontend types, and BUILD-002 frontend tests. Do not inspect or modify backend, Framework, other SPEC paths, or unrelated frontend features.",
      "Run only BUILD-002-relevant frontend tests and validation for the changed scope; do not run unrelated suites, broad linting, or build diagnostics.",
      "Stop immediately after scoped implementation, required validation, and a concise candidate summary. Do not spend turns on bookkeeping or post-summary exploration.",
    ].join("\n"));
    const repair = buildRepairContext(state, task, attempt);
    if (repair) common.splice(2, 0, [
      "REPAIR CONTEXT (persisted framework evidence):",
      `Current attempt: ${repair.attempt}`,
      `Previous attempt result: ${repair.previous_attempt_result}`,
      `Failing validation/check: ${repair.failing_validation_or_check}`,
      `Blocker/error summary: ${repair.blocker_summary}`,
      `Explicit repair objective: ${repair.repair_objective}`,
      `Allowed modification scope: ${repair.allowed_scope.join(", ")}`,
      "Make only the bounded changes required to resolve this blocker. Unrelated feature changes, contract changes, and edits outside the allowed scope are prohibited.",
      "Do not report completion without either making the required repair or independently demonstrating that the persisted blocker is already resolved.",
    ].join("\n"));
  }
  return common.join("\n\n");
}

function defaultPreflight(adapter, task) {
  const health = adapter.healthcheck();
  if (!health.cli || !health.authenticated) throw new Error(`${task.id} provider preflight failed: ${health.detail}`);
}

export function routedProviderCandidates(task, models, config) {
  if (task.role.primary === "reviewer") return [reviewerProviderForTask(task, models, config)];
  const route = models.role_router[task.role.primary] ?? {};
  return [route.primary, route.fallback].filter(Boolean);
}

export function postDispatchFallbackEligibility({
  task,
  primary,
  fallback,
  providerSessionTerminated = false,
  candidatePresent = false,
  worktreeDiff = false,
  failureEvidencePersisted = false,
  humanAuthorization,
  fallbackAttempts = 0,
}) {
  const failures = [];
  if (!task || task.role?.primary === "reviewer") failures.push("fallback is limited to implementation tasks");
  if (!primary || !fallback || primary === fallback) failures.push("a distinct frozen fallback provider is required");
  if (!providerSessionTerminated) failures.push("primary provider session is still live");
  if (candidatePresent) failures.push("an acceptable candidate already exists");
  if (worktreeDiff) failures.push("worktree contains unhandled changes");
  if (!failureEvidencePersisted) failures.push("primary failure evidence is not persisted");
  if (fallbackAttempts > 0) failures.push("fallback is already exhausted");
  if (!humanAuthorization?.approved || !humanAuthorization.actor || !humanAuthorization.reason) {
    failures.push("explicit Human authorization with actor and reason is required");
  }
  return { eligible: failures.length === 0, failures };
}

export function persistedFailureFallbackEligibility({ state, task, models, humanAuthorization }) {
  const route = models?.role_router?.[task?.role?.primary] ?? {};
  const primaryAttempts = (state?.provider_calls ?? []).filter((call) => call.task === task.id && call.provider === route.primary && call.billable_dispatch);
  const blocked = (state?.events ?? []).some((event) => event.type === "PIPELINE_EXECUTION_BLOCKED");
  const recovery = humanAuthorization?.recovery ?? {};
  const failures = [];
  if (!task || task.role?.primary === "reviewer") failures.push("fallback is limited to implementation tasks");
  if (!route.primary || !route.fallback) failures.push("frozen primary and fallback route are required");
  if (!primaryAttempts.length) failures.push("no persisted primary dispatch exists");
  if (!blocked) failures.push("primary failure evidence is not persisted");
  if (!recovery.primary_terminated || !recovery.no_live_session || !recovery.no_candidate || !recovery.worktree_safe) failures.push("recovery qualification evidence is incomplete");
  if (!humanAuthorization?.approved || !humanAuthorization.actor || !humanAuthorization.reason) failures.push("explicit Human authorization with actor and reason is required");
  if ((state?.provider_calls ?? []).some((call) => call.task === task.id && call.provider === route.fallback && call.billable_dispatch)) failures.push("fallback is already exhausted");
  return { eligible: failures.length === 0, failures, primary: route.primary, fallback: route.fallback, primaryAttempts: primaryAttempts.length };
}

function createTaskWorktree(repoRoot, root, document, task, provider, attempt) {
  const suffix = `${process.pid}-${Date.now()}`;
  const branch = `task/${document.feature.id}-${task.id}-${provider}-${attempt}-${suffix}`;
  const path = join(root, document.feature.id, `${task.id.toLowerCase()}-${provider}-${suffix}`);
  mkdirSync(dirname(path), { recursive: true });
  command("git", ["worktree", "add", "-b", branch, path, "HEAD"], repoRoot);
  return { branch, path };
}

function removeTaskWorktree(repoRoot, worktree) {
  try { command("git", ["worktree", "remove", "--force", worktree.path], repoRoot); } catch {}
  try { command("git", ["branch", "-D", worktree.branch], repoRoot); } catch {}
}

function commitAndIntegrate(repoRoot, worktree, task) {
  command("git", ["add", "-A"], worktree.path);
  command("git", ["commit", "-m", `feat: execute ${task.id}`], worktree.path);
  const commit = command("git", ["rev-parse", "HEAD"], worktree.path);
  command("git", ["cherry-pick", commit], repoRoot);
  return command("git", ["rev-parse", "HEAD"], repoRoot);
}

function persistStateCommit(repoRoot, statePath, taskId) {
  const repoPath = relative(repoRoot, statePath);
  command("git", ["add", repoPath], repoRoot);
  command("git", ["commit", "-m", `chore: record ${taskId} pipeline evidence`], repoRoot);
  return command("git", ["rev-parse", "HEAD"], repoRoot);
}

export async function runLeanPipeline({ repoRoot, aiRoot, loaded, plan, models, providers, config, hooks = {}, recoverOrphan = false, fallbackAuthorization = null, reviewAuthorization = null }) {
  const statePath = loaded.statePath;
  const lockPath = `${statePath}.runner.lock`;
  let lock;
  let state = plan.state;
  try {
    const acquired = acquireRunnerLock(lockPath, loaded.document.feature.id, {
      recoverOrphan,
      state,
      persist: (next) => { state = next; atomicJson(statePath, next); },
    });
    lock = acquired.lock;
  } catch (error) { throw error; }
  try {
    const branch = command("git", ["branch", "--show-current"], repoRoot);
    if (branch !== loaded.document.feature.branch) throw new Error(`Lean execution must run on ${loaded.document.feature.branch}`);
    if (command("git", ["status", "--porcelain", "--untracked-files=no"], repoRoot)) throw new Error("Tracked working tree must be clean before Lean execution");
    const taskId = plan.next[0];
    if (!taskId) {
      if (state.lifecycle === "BUILDING") {
        state = transitionLean(state, "REVIEW", { reason: "BUILDING_DAG_INTEGRATED" });
        atomicJson(statePath, state);
        persistStateCommit(repoRoot, statePath, "BUILDING-DAG");
      }
      return { state, dispatched: false, next: null };
    }
    const task = loaded.document.tasks.find((candidate) => candidate.id === taskId);
    const candidates = routedProviderCandidates(task, models, config);
    if (!candidates.length) throw new Error(`${task.id} has no configured provider route`);
    const reviewerResolution = task.role.primary === "reviewer"
      ? resolveReviewerForCandidate(task, models, config, state)
      : null;
    let provider = reviewerResolution?.provider ?? candidates[0];
    let adapter;
    const persistedFallback = task.role.primary !== "reviewer"
      ? persistedFailureFallbackEligibility({ state, task, models, humanAuthorization: fallbackAuthorization })
      : { eligible: false, failures: ["reviewer tasks cannot use fallback"] };
    if (task.role.primary === "reviewer") {
      assertIndependentReviewer(state, provider);
      if (reviewerResolution.substitution) {
        const existingCandidate = candidateEvidence(repoRoot, state.spec_id);
        const reconciliation = reconcileReviewerSubstitutionEvidence(state, task.id, reviewerResolution.substitution, {
          candidateFrozen: Boolean(existingCandidate),
          ledgerRecords: existingCandidate?.records ?? [],
        });
        state = reconciliation.state;
        if (reconciliation.changed) atomicJson(statePath, state);
      }
    }
    if (task.role.primary === "reviewer" && state.lifecycle === "BUILDING") {
      const buildTasks = loaded.document.tasks.filter((candidate) => candidate.role.primary !== "reviewer");
      if (!buildTasks.every((candidate) => state.evidence.integrated_tasks?.includes(candidate.id))) throw new Error("All BUILD tasks must be integrated before final candidate freeze");
      state = transitionLean(state, "REVIEW", { reason: "FINAL_CANDIDATE_PREPARED" });
      const candidateSha = command("git", ["rev-parse", "HEAD"], repoRoot);
      const checkPlan = candidateCheckPlan({ candidateSha, risk: task.risk });
      writeFileSync(join(loaded.directory, "review.md"), [
        `# ${state.spec_id} Final Candidate Review`, "",
        "The tracked review package is complete at candidate freeze.",
        "Deterministic checks run in parallel; CI and independent review bind to the same immutable candidate SHA.",
        `Candidate check plan: ${JSON.stringify(checkPlan)}`,
        "CI, independent review, Human Approval, provider accounting, timestamps, and closure are recorded in the non-HEAD-mutating evidence ledger and GitHub evidence.", "",
      ].join("\n"));
      atomicJson(statePath, state);
      command("git", ["add", relative(repoRoot, statePath), relative(repoRoot, join(loaded.directory, "review.md"))], repoRoot);
      command("git", ["commit", "-m", "chore: prepare immutable final candidate"], repoRoot);
      state.head_sha = command("git", ["rev-parse", "HEAD"], repoRoot);
    }
    const frozen = task.role.primary === "reviewer" ? freezeCandidate(repoRoot, state, task.id) : null;
    const priorEvidence = frozen ? candidateEvidence(repoRoot, state.spec_id).records : [];
    let reviewPackage = null;
    let reviewPayload = null;
    let evidenceRetryAuthorized = false;
    if (frozen) {
      reviewPackage = createReviewEvidencePackage(repoRoot, state, { candidateSha: frozen.candidate_sha });
      reviewPayload = prepareReviewEvidenceTransport(reviewPackage, {
        candidateSha: frozen.candidate_sha,
        maxPayloadBytes: config.reviewer_evidence_transport?.max_payload_bytes,
      });
      appendEvidence(repoRoot, state.spec_id, frozen.candidate_sha, "REVIEW_EVIDENCE_PACKAGE", {
        task: task.id, candidate_sha: frozen.candidate_sha, base_sha: reviewPackage.package.base_sha,
        package_digest: reviewPackage.digest, transport: reviewPayload.transport, payload_bytes: reviewPayload.payload_bytes,
      });
      const retry = historicalReviewRetryEligibility({ records: priorEvidence, candidateSha: frozen.candidate_sha, reviewer: provider, authorization: reviewAuthorization });
      const blockedUnverifiable = priorEvidence.findLast((record) =>
        record.type === "INDEPENDENT_REVIEW"
          && record.candidate_sha === frozen.candidate_sha
          && record.payload?.task === task.id
          && record.payload?.result === "BLOCKED_UNVERIFIABLE"
          && record.payload?.head_sha === frozen.candidate_sha
      );
      if (blockedUnverifiable && !retry.eligible) throw new Error(`Evidence-only re-review requires explicit Human authorization: ${retry.failures.join("; ")}`);
      if (retry.eligible) {
        evidenceRetryAuthorized = true;
        appendEvidence(repoRoot, state.spec_id, frozen.candidate_sha, "REVIEW_RETRY_AUTHORIZED", { task: task.id, candidate_sha: frozen.candidate_sha, original_reviewer: retry.prior_review.provider, authorization: reviewAuthorization });
      }
    }
    const acceptedReview = acceptedReviewForCandidate(priorEvidence, task.id, frozen?.candidate_sha);
    if (acceptedReview) {
      state.evidence = { ...state.evidence, integrated_tasks: [...new Set([...(state.evidence.integrated_tasks ?? []), task.id])], independent_review: acceptedReview.payload };
      return { state, dispatched: false, reused: true, task: task.id, provider: acceptedReview.payload.provider, result: "PASS" };
    }
    const adapters = (hooks.createAdapters ?? createAdapters)(providers.providers);
    let preflightError;
    if (persistedFallback.eligible) {
      provider = persistedFallback.fallback;
      adapter = adapters[provider];
      state = appendEvent(state, {
        type: "PERSISTED_PRIMARY_FAILURE_FALLBACK_AUTHORIZED",
        task: task.id,
        primary_provider: persistedFallback.primary,
        fallback_provider: persistedFallback.fallback,
        primary_attempts: persistedFallback.primaryAttempts,
        authorization: fallbackAuthorization,
      });
      atomicJson(statePath, state);
    } else {
      const preflightCandidates = task.role.primary === "reviewer" ? [provider] : candidates;
      for (const candidate of preflightCandidates) {
        if (!providers.providers[candidate] || !adapters[candidate]) continue;
        try {
          (hooks.preflight ?? defaultPreflight)(adapters[candidate], task);
          provider = candidate;
          adapter = adapters[candidate];
          break;
        } catch (error) { preflightError = error; }
      }
    }
    if (!adapter) throw preflightError ?? new Error(`${task.id} has no healthy routed provider`);
    const attempts = task.role.primary === "reviewer"
      ? providerAttemptCount(state, priorEvidence, task.id)
      : state.provider_calls.filter((event) => event.task === task.id && event.provider === provider && event.billable_dispatch).length;
    const limit = task.role.primary === "reviewer"
      ? reviewAttemptLimit(config.provider_call_limits[provider], evidenceRetryAuthorized)
      : config.provider_call_limits[provider];
    const preflightInput = {
      route: provider,
      authenticated: true,
      budgetRemaining: limit - attempts,
      worktreeReady: true,
      dependenciesReady: (task.dependencies ?? []).every((dependency) => state.evidence.integrated_tasks?.includes(dependency)),
      servicesReady: true,
      task,
      targetPaths: task.preflight?.target_paths ?? [],
      scopePaths: task.preflight?.scope_paths ?? [],
      repoRoot,
      validationCommands: task.preflight?.validation_commands ?? [],
      availableCommands: task.preflight?.available_commands ?? [],
      candidateIntegrationReady: task.preflight?.candidate_integration_ready ?? true,
      requiredFrameworkCommits: config.required_framework_commits ?? [],
      mergedFrameworkCommits: config.merged_framework_commits ?? [],
      frameworkBinding: config.framework_binding ?? {},
      expectedBinding: config.expected_framework_binding ?? {},
      humanApprovals: task.role.primary === "reviewer" ? { contract_freeze: state.contract_freeze?.decision === "APPROVED" } : {},
    };
    const staticPreflight = collectPreflightBlockers({ ...preflightInput, requireRuntimeQualification: false });
    if (!staticPreflight.ok) throw new Error(`Preflight blockers: ${staticPreflight.blockers.map((blocker) => `${blocker.code}: ${blocker.message}`).join("; ")}`);
    let runtimeTelemetry = null;
    if (task.role.primary !== "reviewer") {
      try {
        runtimeTelemetry = await qualifyBuildProvider({ adapter, task, provider, hooks });
        state = appendEvent(state, { type: "PROVIDER_RUNTIME_QUALIFIED", task: task.id, provider, telemetry: runtimeTelemetry });
        atomicJson(statePath, state);
      } catch (error) {
        const classification = error.classification ?? classifyRuntimeFailure(error.message, { preDispatch: true });
        const message = boundedEvidenceText(error.message);
        state = appendEvent(state, {
          type: "PROVIDER_RUNTIME_QUALIFICATION_FAILED",
          task: task.id,
          provider,
          classification,
          message,
          telemetry: error.telemetry ?? null,
        });
        atomicJson(statePath, state);
        throw Object.assign(error, { classification, runtimeTelemetry: error.telemetry ?? null });
      }
    }
    const preflight = collectPreflightBlockers({
      ...preflightInput,
      runtimeQualification: runtimeTelemetry ?? { runtime_qualification_result: "PASS" },
    });
    if (!preflight.ok) throw new Error(`Preflight blockers: ${preflight.blockers.map((blocker) => `${blocker.code}: ${blocker.message}`).join("; ")}`);
    const protocolInvalidAttempts = priorEvidence.filter((record) => record.type === "PROTOCOL_INVALID").length;
    if (task.role.primary === "reviewer" && protocolInvalidAttempts >= 2) throw new Error("Provider protocol validation failed after the single allowed retry");
    if (attempts >= limit) throw new Error(`${provider} call budget exceeded for ${task.id}`);
    const dispatchEvent = {
      spec_id: state.spec_id, task: task.id, role: task.role.primary, provider,
      purpose: task.role.primary === "reviewer" ? "independent review" : "implementation",
      attempt: attempts, semantic_input_hash: state.semantic_input_digest, billable_dispatch: true,
      transport: "DISPATCHED", parse: "PENDING", accepted_result: "PENDING",
      ...(runtimeTelemetry ? { runtime_qualification: runtimeTelemetry } : {}),
      ...(reviewerResolution?.substitution ? { reviewer_substitution: reviewerResolution.substitution } : {}),
      ...(persistedFallback.eligible ? { fallback_from: persistedFallback.primary, authorization: fallbackAuthorization } : {}),
    };
    state = recordProviderCall({ ...state, current_blocker: null }, dispatchEvent);
    state = appendEvent(state, { type: "TASK_DISPATCHED", task: task.id, provider, attempt: attempts });
    if (frozen) appendEvidence(repoRoot, state.spec_id, frozen.candidate_sha, "PROVIDER_CALL", dispatchEvent);
    else atomicJson(statePath, state);

    if (task.role.primary === "reviewer") {
      const reviewedHead = frozen.candidate_sha;
      const result = await adapter.run(task, taskPrompt(task, loaded, state, repoRoot, attempts, reviewPayload), repoRoot);
      const rawResponse = result.raw_response ?? (result.stdout || null);
      if (!rawResponse) {
        appendEvidence(repoRoot, state.spec_id, frozen.candidate_sha, "REVIEW_TRANSPORT_FAILURE", {
          task: task.id, provider, attempt: attempts, invocation_id: result.invocation_id ?? null,
          candidate_sha: reviewedHead, package_digest: reviewPackage?.digest ?? null,
          reason: "provider invocation returned no raw response before parser",
        });
        throw new Error(`REVIEW_TRANSPORT_FAILURE: ${provider} returned no raw response`);
      }
      let rawEvidence;
      try {
        rawEvidence = persistReviewerRawResponse(repoRoot, {
          specId: state.spec_id, task: task.id, provider, model: process.env.XAI_MODEL ?? null,
          invocationId: result.invocation_id ?? null, candidateSha: reviewedHead,
          packageDigest: reviewPackage?.digest ?? null, rawResponse,
        });
      } catch (error) {
        appendEvidence(repoRoot, state.spec_id, frozen.candidate_sha, "REVIEW_TRANSPORT_FAILURE", {
          task: task.id, provider, attempt: attempts, invocation_id: result.invocation_id ?? null,
          candidate_sha: reviewedHead, package_digest: reviewPackage?.digest ?? null, reason: error.message,
        });
        throw error;
      }
      if (!result.ok) throw new Error(`${provider} provider failed: ${result.stderr || result.stdout}`);
      let report;
      try {
        report = parseIndependentReview(result.stdout, provider);
      } catch (error) {
        appendEvidence(repoRoot, state.spec_id, frozen.candidate_sha, "PROTOCOL_INVALID", {
          task: task.id, provider, attempt: attempts, message: error.message, raw_evidence_id: rawEvidence.evidence_id,
          retry_allowed: protocolRetryAllowed(protocolInvalidAttempts, config.provider_protocol?.invalid_output_retries ?? 1),
        });
        throw new Error(`Provider protocol validation failed for ${provider}: ${error.message}`);
      }
      const resultEvent = {
        spec_id: state.spec_id, task: task.id, role: task.role.primary, provider,
        purpose: "independent review result", attempt: attempts, semantic_input_hash: state.semantic_input_digest,
        billable_dispatch: false, transport: "PASS", parse: "PASS", accepted_result: report.result,
        raw_evidence_id: rawEvidence.evidence_id,
      };
      state = recordProviderCall(state, resultEvent);
      appendEvidence(repoRoot, state.spec_id, frozen.candidate_sha, "PROVIDER_CALL", resultEvent);
      appendEvidence(repoRoot, state.spec_id, frozen.candidate_sha, "INDEPENDENT_REVIEW", {
        task: task.id, provider, result: report.result, head_sha: reviewedHead,
        semantic_input_digest: state.semantic_input_digest, summary: report.summary,
        package_digest: reviewPackage?.digest ?? null,
      });
      if (report.result !== "PASS") throw Object.assign(new Error(`Independent review ${report.result}: ${report.summary}`), { reviewResult: report.result });
      state.evidence = { ...state.evidence, integrated_tasks: [...new Set([...(state.evidence.integrated_tasks ?? []), task.id])], independent_review: { result: "PASS", provider, head_sha: reviewedHead, semantic_input_digest: state.semantic_input_digest, summary: report.summary } };
      state = appendEvent(state, { type: "TASK_INTEGRATED", task: task.id, provider, reviewed_head_sha: reviewedHead });
      return { state, dispatched: true, task: task.id, provider, result: report.result };
    }

    const worktree = createTaskWorktree(repoRoot, join(aiRoot, "worktrees"), loaded.document, task, provider, attempts);
    try {
      const before = command("git", ["rev-parse", "HEAD"], worktree.path);
      const repairContext = buildRepairContext(state, task, attempts);
      let resultAttempt = attempts;
      let result;
      try {
        result = await adapter.run(task, taskPrompt(task, loaded, state, repoRoot, attempts), worktree.path);
      } catch (error) {
        result = { ok: false, stderr: error.message };
      }
      if (!result.ok) {
        const failureClassification = classifyRuntimeFailure(result.stderr || result.stdout || "unknown provider failure", { candidatePresent: false });
        const primaryFailure = `${provider} provider failed: ${result.stderr || result.stdout || "unknown provider failure"}`;
        const persistedPrimaryFailure = boundedEvidenceText(primaryFailure);
        const fallback = candidates[1];
        const primaryWorktreeDiff = changedPaths(worktree.path).length > 0;
        state = recordProviderCall(state, {
          spec_id: state.spec_id, task: task.id, role: task.role.primary, provider,
          purpose: "implementation result", attempt: attempts, semantic_input_hash: state.semantic_input_digest,
          billable_dispatch: false, transport: "FAILED", parse: "NOT_APPLICABLE", accepted_result: "BLOCKED",
          failure: persistedPrimaryFailure,
          classification: failureClassification,
          telemetry: result.telemetry ?? runtimeTelemetry,
        });
        state = appendEvent(state, { type: "PRIMARY_PROVIDER_FAILED", task: task.id, provider, attempt: attempts, message: persistedPrimaryFailure, fallback_eligible: false });
        state.events[state.events.length - 1].classification = failureClassification;
        state.events[state.events.length - 1].telemetry = result.telemetry ?? runtimeTelemetry;
        atomicJson(statePath, state);
        const fallbackDecision = postDispatchFallbackEligibility({
          task,
          primary: provider,
          fallback,
          providerSessionTerminated: true,
          candidatePresent: false,
          worktreeDiff: primaryWorktreeDiff,
          failureEvidencePersisted: true,
          humanAuthorization: fallbackAuthorization,
          fallbackAttempts: state.provider_calls.filter((event) => event.task === task.id && event.provider === fallback && event.billable_dispatch).length,
        });
        state.events[state.events.length - 1].fallback_eligible = fallbackDecision.eligible;
        atomicJson(statePath, state);
        if (!fallbackDecision.eligible) throw new Error(persistedPrimaryFailure);
        command("git", ["reset", "--hard", before], worktree.path);
        command("git", ["clean", "-fd"], worktree.path);
        state = appendEvent(state, { type: "POST_DISPATCH_FALLBACK_AUTHORIZED", task: task.id, primary_provider: provider, fallback_provider: fallback, authorization: fallbackAuthorization, reason: "primary dispatched then failed without candidate; disposable worktree reset" });
        state = appendEvent(state, { type: "FALLBACK_WORKTREE_RESET", task: task.id, worktree: worktree.path });
        atomicJson(statePath, state);
        if (!providers.providers[fallback] || !adapters[fallback]) throw new Error(`${task.id} fallback provider ${fallback} is not configured`);
        (hooks.preflight ?? defaultPreflight)(adapters[fallback], task);
        provider = fallback;
        adapter = adapters[fallback];
        const fallbackRuntimeTelemetry = await qualifyBuildProvider({ adapter, task, provider, hooks });
        const fallbackAttempts = state.provider_calls.filter((event) => event.task === task.id && event.provider === fallback && event.billable_dispatch).length;
        if (fallbackAttempts >= config.provider_call_limits[fallback]) throw new Error(`${fallback} fallback call budget exceeded for ${task.id}`);
        const fallbackDispatch = {
          spec_id: state.spec_id, task: task.id, role: task.role.primary, provider,
          purpose: "bounded post-dispatch fallback implementation", attempt: fallbackAttempts,
          semantic_input_hash: state.semantic_input_digest, billable_dispatch: true,
          transport: "DISPATCHED", parse: "PENDING", accepted_result: "PENDING",
          fallback_from: candidates[0], authorization: fallbackAuthorization,
          runtime_qualification: fallbackRuntimeTelemetry,
        };
        state = recordProviderCall(state, fallbackDispatch);
        state = appendEvent(state, { type: "FALLBACK_PROVIDER_DISPATCHED", task: task.id, provider, attempt: fallbackAttempts, from: candidates[0] });
        atomicJson(statePath, state);
        resultAttempt = fallbackAttempts;
        result = await adapter.run(task, taskPrompt(task, loaded, state, repoRoot, fallbackAttempts), worktree.path);
        if (!result.ok) throw new Error(`${provider} fallback provider failed: ${result.stderr || result.stdout || "unknown provider failure"}`);
      }
      if (command("git", ["rev-parse", "HEAD"], worktree.path) !== before) throw new Error("Provider must not create commits; runner owns integration history");
      const changes = changedPaths(worktree.path);
      const policy = validateChangedPaths(task, changes);
      if (!policy.ok) throw new Error(`${task.id} scope validation failed: ${(policy.violations ?? []).join(", ")}`);
      if (!changes.length) {
        if (attempts <= 0) throw new Error(`${task.id} scope validation failed: no changes`);
        const independentlyResolved = await (hooks.verifyNoChangeRepair ?? (() => false))({ task, worktree: worktree.path, state, repairContext });
        if (!independentlyResolved) throw new Error(`${task.id} unresolved repair produced no changes; persisted repair context remains required`);
        state = recordProviderCall(state, {
          spec_id: state.spec_id, task: task.id, role: task.role.primary, provider,
          purpose: "implementation result", attempt: attempts, semantic_input_hash: state.semantic_input_digest,
          billable_dispatch: false, transport: "PASS", parse: "NOT_APPLICABLE", accepted_result: "VERIFIED_NO_CHANGE",
        });
        state.evidence = { ...state.evidence, integrated_tasks: [...new Set([...(state.evidence.integrated_tasks ?? []), task.id])] };
        state = appendEvent(state, { type: "TASK_INTEGRATED", task: task.id, provider, head_sha: command("git", ["rev-parse", "HEAD"], repoRoot), resolution: "INDEPENDENTLY_VERIFIED_NO_CHANGE" });
        state.current_blocker = null;
        atomicJson(statePath, state);
        persistStateCommit(repoRoot, statePath, task.id);
        return { state, dispatched: true, task: task.id, provider, result: "VERIFIED_NO_CHANGE" };
      }
      await (hooks.validateTask ?? (() => {}))(task, worktree.path);
      const integratedHead = commitAndIntegrate(repoRoot, worktree, task);
      state = recordProviderCall(state, {
        spec_id: state.spec_id, task: task.id, role: task.role.primary, provider,
        purpose: "implementation result", attempt: resultAttempt, semantic_input_hash: state.semantic_input_digest,
        billable_dispatch: false, transport: "PASS", parse: "NOT_APPLICABLE", accepted_result: "INTEGRATED",
      });
      state.evidence = { ...state.evidence, integrated_tasks: [...new Set([...(state.evidence.integrated_tasks ?? []), task.id])], task_commits: { ...(state.evidence.task_commits ?? {}), [task.id]: integratedHead } };
      state = appendEvent(state, { type: "TASK_INTEGRATED", task: task.id, provider, head_sha: integratedHead });
      state.head_sha = integratedHead;
      atomicJson(statePath, state);
      persistStateCommit(repoRoot, statePath, task.id);
      return { state, dispatched: true, task: task.id, provider, result: "INTEGRATED" };
    } finally {
      removeTaskWorktree(repoRoot, worktree);
    }
  } catch (error) {
    const classification = error.classification ?? classifyRuntimeFailure(error.message, { candidatePresent: Boolean(candidateEvidence(repoRoot, state.spec_id)) });
    const message = boundedEvidenceText(error.message);
    state = appendEvent({ ...state, current_blocker: { code: classification, message, detected_at: new Date().toISOString(), telemetry: error.runtimeTelemetry ?? error.telemetry ?? null } }, { type: "PIPELINE_EXECUTION_BLOCKED", classification, message, telemetry: error.runtimeTelemetry ?? error.telemetry ?? null });
    const frozen = candidateEvidence(repoRoot, state.spec_id);
    if (frozen && command("git", ["rev-parse", "HEAD"], repoRoot) === frozen.candidate_sha) appendEvidence(repoRoot, state.spec_id, frozen.candidate_sha, "PIPELINE_EXECUTION_BLOCKED", { message });
    else atomicJson(statePath, state);
    throw error;
  } finally {
    if (lock !== undefined) closeSync(lock);
    if (existsSync(lockPath)) unlinkSync(lockPath);
  }
}
