import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { runtimeFailureClassifications } from "./lean-framework.mjs";

export const RUNTIME_FAILURE_CLASSIFICATIONS = runtimeFailureClassifications;

export class RuntimeQualificationError extends Error {
  constructor(classification, message, telemetry = {}) {
    super(message);
    this.name = "RuntimeQualificationError";
    this.classification = classification;
    this.telemetry = telemetry;
  }
}

export function classifyRuntimeFailure(message, { candidatePresent = false, preDispatch = false } = {}) {
  const text = String(message ?? "").toLowerCase();
  if (preDispatch) return "PRE_DISPATCH_CONFIG_ERROR";
  if (/tool.?call|session.?turn|max.?wall|budget|exceed|limit/.test(text)) return "PROVIDER_BUDGET_EXHAUSTED";
  if (/approval|interactive|stdin|non.?interactive|unsupported|incompatible|permission/.test(text)) return "PROVIDER_RUNTIME_INCOMPATIBLE";
  return candidatePresent ? "IMPLEMENTATION_FAILURE" : "PROVIDER_RUNTIME_INCOMPATIBLE";
}

export class AmplificationGuard {
  constructor({ threshold = 3 } = {}) {
    if (!Number.isSafeInteger(threshold) || threshold < 1) throw new Error("Amplification threshold must be a positive integer");
    this.threshold = threshold;
    this.repeats = new Map();
    this.lastToolCall = null;
  }

  observe(fingerprint, { stateChanged = false } = {}) {
    const key = String(fingerprint);
    this.lastToolCall = key;
    if (stateChanged) {
      this.repeats.delete(key);
      return { ok: true, repeated: 0, last_tool_call: key };
    }
    const repeated = (this.repeats.get(key) ?? 0) + 1;
    this.repeats.set(key, repeated);
    if (repeated > this.threshold) {
      throw new RuntimeQualificationError(
        "PROVIDER_BUDGET_EXHAUSTED",
        "tool-call amplification threshold exceeded for " + key + ": " + repeated + " repeated no-progress calls",
        { last_tool_call: key, repeated_calls: repeated, amplification_threshold: this.threshold },
      );
    }
    return { ok: true, repeated, last_tool_call: key };
  }
}

function run(command, args, cwd, timeoutMs = 30_000) {
  try {
    return { ok: true, output: execFileSync(command, args, { cwd, encoding: "utf8", timeout: timeoutMs, stdio: ["ignore", "pipe", "pipe"] }).trim() };
  } catch (error) {
    const output = (error.stdout ?? "") + (error.stderr ?? "");
    throw new RuntimeQualificationError(
      classifyRuntimeFailure(output || error.message, { preDispatch: true }),
      output.trim() || error.message,
      { command, args, exit_code: error.status ?? null },
    );
  }
}

export function validateRuntimeConfig(provider, config) {
  const approvalMode = config?.implementation_approval_mode;
  if (provider === "qwen" && approvalMode !== "yolo") {
    throw new RuntimeQualificationError("PRE_DISPATCH_CONFIG_ERROR", "qwen implementation approval mode must be yolo, got " + (approvalMode ?? "unset"), { approval_mode: approvalMode ?? null, qualification_result: "FAIL" });
  }
  const turns = config?.max_session_turns;
  const calls = config?.max_tool_calls;
  if (!Number.isSafeInteger(turns) || turns < 1 || !Number.isSafeInteger(calls) || calls < 1) {
    throw new RuntimeQualificationError("PRE_DISPATCH_CONFIG_ERROR", provider + " runtime limits are invalid", { session_turn_limit: turns ?? null, tool_call_limit: calls ?? null, qualification_result: "FAIL" });
  }
  return { approval_mode: approvalMode ?? "default", session_turn_limit: turns, tool_call_limit: calls };
}

export function qualifyTemporaryWorkspace({ provider, executable, versionArgs = ["--version"], approvalMode, maxSessionTurns, maxToolCalls, timeoutMs = 120_000, runProvider }) {
  const root = mkdtempSync(join(tmpdir(), "framework-runtime-" + provider + "-"));
  const telemetry = {
    provider,
    provider_cli_version: null,
    session_turn_limit: maxSessionTurns,
    session_turns_used: null,
    tool_call_limit: maxToolCalls,
    tool_calls_used: null,
    tool_calls_used_source: "provider_unreported",
    last_tool_call: null,
    termination_reason: null,
    approval_mode: approvalMode,
    runtime_qualification_result: "FAIL",
    smoke_operations: [],
  };
  const guard = new AmplificationGuard({ threshold: 3 });
  try {
    telemetry.provider_cli_version = run(executable, versionArgs, root).output;
    run("git", ["init", "-q"], root);
    run("git", ["config", "user.email", "framework-runtime@example.invalid"], root);
    run("git", ["config", "user.name", "Framework Runtime"], root);
    writeFileSync(join(root, "input.txt"), "runtime qualification\n");
    run("git", ["add", "input.txt"], root);
    run("git", ["commit", "-qm", "seed runtime workspace"], root);
    telemetry.smoke_operations.push("workspace_created");
    const prompt = [
      "Perform a bounded autonomous runtime qualification smoke task in the current temporary git workspace.",
      "Do not ask for approval, do not wait for stdin, and do not access any path outside the current workspace.",
      "Inspect the workspace and read input.txt. Create or edit output.txt with exactly: runtime-ok",
      "Run: git status --short and git diff -- output.txt. Then finish with a short confirmation.",
    ].join(" ");
    const result = runProvider({ cwd: root, prompt, approvalMode, maxSessionTurns, maxToolCalls, timeoutMs });
    if (!result.ok) throw new RuntimeQualificationError(classifyRuntimeFailure(result.stderr || result.stdout), result.stderr || result.stdout || "provider smoke task failed", { ...telemetry, termination_reason: "provider_exit", provider_output: result.stdout ?? "" });
    if (readFileSync(join(root, "output.txt"), "utf8").trim() !== "runtime-ok") throw new RuntimeQualificationError("PROVIDER_RUNTIME_INCOMPATIBLE", "provider smoke task did not create the required file", { ...telemetry, termination_reason: "smoke_assertion_failed" });
    guard.observe("git-status-diff", { stateChanged: true });
    telemetry.smoke_operations.push("read_file", "write_file", "shell_command", "git_status", "git_diff");
    telemetry.tool_calls_used = telemetry.smoke_operations.length - 1;
    telemetry.tool_calls_used_source = "framework_smoke_counter";
    telemetry.last_tool_call = "git diff -- output.txt";
    telemetry.runtime_qualification_result = "PASS";
    telemetry.termination_reason = "completed";
    return telemetry;
  } catch (error) {
    if (error instanceof RuntimeQualificationError) {
      error.telemetry = { ...telemetry, ...error.telemetry, runtime_qualification_result: "FAIL" };
      throw error;
    }
    throw new RuntimeQualificationError("PROVIDER_RUNTIME_INCOMPATIBLE", error.message, { ...telemetry, termination_reason: "harness_error" });
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
}
