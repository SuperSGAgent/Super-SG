import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { qualifyTemporaryWorkspace, validateRuntimeConfig } from "./runtime-qualification.mjs";
import { GROK_BUILD_DEFAULT_MAX_SESSION_TURNS, GROK_BUILD_DEFAULT_MAX_TOOL_CALLS, qualifyGrokTemporaryWorkspace, runGrokBuildToolLoop } from "./grok-runtime.mjs";

export function parseJsonObject(text, label = "provider output") {
  let value;
  try {
    value = JSON.parse(text);
  } catch {
    throw new Error(`${label} is not valid JSON`);
  }
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error(`${label} must be a JSON object`);
  return value;
}

export const QWEN_BUILD_DEFAULT_MAX_TOOL_CALLS = 70;
export const QWEN_BUILD_MAX_TOOL_CALLS_HARD_LIMIT = 100;
export const QWEN_BUILD_DEFAULT_MAX_SESSION_TURNS = 30;
export const QWEN_BUILD_MAX_SESSION_TURNS_HARD_LIMIT = 60;

export function resolveQwenMaxToolCalls(task, config = {}) {
  const budget = task?.execution?.max_tool_calls ?? config.max_tool_calls ?? QWEN_BUILD_DEFAULT_MAX_TOOL_CALLS;
  if (!Number.isSafeInteger(budget) || budget < 1 || budget > QWEN_BUILD_MAX_TOOL_CALLS_HARD_LIMIT) {
    throw new Error(`Invalid Qwen max-tool-calls budget: ${budget}`);
  }
  return budget;
}

export function assertToolCallBudget(observed, budget) {
  if (!Number.isSafeInteger(observed) || !Number.isSafeInteger(budget) || observed > budget) {
    throw new Error(`QWEN_TOOL_CALL_BUDGET_EXCEEDED: observed ${observed} > budget ${budget}`);
  }
  return true;
}

export function resolveQwenMaxSessionTurns(task, config = {}) {
  const turns = task?.execution?.max_session_turns ?? config.max_session_turns ?? QWEN_BUILD_DEFAULT_MAX_SESSION_TURNS;
  if (!Number.isSafeInteger(turns) || turns < 1 || turns > QWEN_BUILD_MAX_SESSION_TURNS_HARD_LIMIT) {
    throw new Error(`Invalid Qwen max-session-turns budget: ${turns}`);
  }
  return turns;
}

export function assertSessionTurnBudget(observed, budget) {
  if (!Number.isSafeInteger(observed) || !Number.isSafeInteger(budget) || observed > budget) {
    throw new Error(`QWEN_SESSION_TURN_BUDGET_EXCEEDED: observed ${observed} > budget ${budget}`);
  }
  return true;
}

export function parseQwenExecutionTelemetry(output = "", { maxTraceEntries = 200 } = {}) {
  const text = String(output ?? "");
  const trace = [];
  let sessionTurnsUsed = null;
  let toolCallsUsed = null;
  let lastToolCall = null;
  for (const line of text.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    let event = null;
    try { event = JSON.parse(trimmed); } catch {}
    const type = event?.type ?? event?.event ?? null;
    const tool = event?.tool_name ?? event?.toolName ?? event?.tool?.name ?? event?.name ?? null;
    const turn = event?.session_turn ?? event?.sessionTurn ?? event?.turn ?? event?.turn_number ?? null;
    const count = event?.tool_calls_used ?? event?.toolCallsUsed ?? event?.tool_call_count ?? null;
    if (Number.isSafeInteger(turn)) sessionTurnsUsed = Math.max(sessionTurnsUsed ?? 0, turn);
    if (Number.isSafeInteger(count)) toolCallsUsed = count;
    if (type && /tool[_ .-]?call/i.test(type)) {
      toolCallsUsed = (toolCallsUsed ?? 0) + 1;
      lastToolCall = tool ?? lastToolCall;
    }
    if (tool && /tool|command|read|write|edit|git/i.test(String(type ?? ""))) lastToolCall = String(tool);
    if (event && trace.length < maxTraceEntries && (type || tool)) trace.push({ type, tool: tool ? String(tool) : null, turn: Number.isSafeInteger(turn) ? turn : null });
  }
  const termination_reason = /max session turns|session.turn/i.test(text)
    ? "session_turn_limit"
    : /max-tool-calls|tool-call budget/i.test(text)
      ? "tool_call_limit"
      : /timed out|timeout/i.test(text)
        ? "timeout"
        : /error|failed|aborted/i.test(text)
          ? "provider_error"
          : "completed";
  return {
    session_turns_used: sessionTurnsUsed,
    tool_calls_used: toolCallsUsed,
    tool_calls_used_source: toolCallsUsed === null ? "provider_unreported" : "provider_trace",
    last_tool_call: lastToolCall,
    per_call_trace: trace,
    termination_reason,
    telemetry_source: trace.length || sessionTurnsUsed !== null || toolCallsUsed !== null ? "provider_output" : "terminal_output_only",
  };
}

export function extractResponsesText(body) {
  const pieces = [];
  for (const item of body.output ?? []) {
    for (const content of item.content ?? []) {
      if ((content.type === "output_text" || content.type === "text") && typeof content.text === "string") pieces.push(content.text);
    }
  }
  if (pieces.length === 0 && typeof body.output_text === "string") pieces.push(body.output_text);
  if (pieces.length === 0) throw new Error("xAI response contains no output text");
  return pieces.join("\n");
}

export function parseResponsesSse(text) {
  const pieces = [];
  for (const block of text.replace(/\r\n/g, "\n").split("\n\n")) {
    const payload = block.split("\n").filter((line) => line.startsWith("data:")).map((line) => line.slice(5).trimStart()).join("\n");
    if (!payload || payload === "[DONE]") continue;
    const event = parseJsonObject(payload, "xAI stream event");
    if (event.type === "response.output_text.delta" && typeof event.delta === "string") pieces.push(event.delta);
    if (event.type === "error" || event.type === "response.failed") throw new Error(`xAI stream failed: ${event.error?.message ?? event.response?.error?.message ?? "unknown error"}`);
  }
  if (pieces.length === 0) throw new Error("xAI stream contains no output text");
  return pieces.join("");
}

async function readResponsesStream(body) {
  if (!body) throw new Error("xAI stream response has no body");
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let encoded = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    encoded += decoder.decode(value, { stream: true });
  }
  encoded += decoder.decode();
  try {
    return { raw: encoded, text: parseResponsesSse(encoded) };
  } catch (error) {
    error.raw = encoded;
    throw error;
  }
}

function formatFetchError(error) {
  const details = [error?.message, error?.cause?.code, error?.cause?.message].filter(Boolean);
  return [...new Set(details)].join(" | ") || "unknown fetch error";
}

export function createReviewSchema(artifactPath = ".ai/artifacts/architecture/ARCH-001-review.json") {
  return {
  type: "object",
  additionalProperties: false,
  required: ["result", "summary", "contract_decisions", "concerns", "artifact_operations"],
  properties: {
    result: { enum: ["APPROVE", "REQUEST_CHANGES", "NEEDS_PRODUCT_DECISION", "NEEDS_ARCHITECTURE_DECISION"] },
    summary: { type: "string" },
    contract_decisions: { type: "array", items: { type: "string" } },
    concerns: { type: "array", items: { type: "string" } },
    artifact_operations: {
      type: "array",
      minItems: 1,
      maxItems: 1,
      items: {
        type: "object",
        additionalProperties: false,
        required: ["operation", "path", "content"],
        properties: {
          operation: { enum: ["create", "update"] },
          path: { const: artifactPath },
          content: { type: "string" },
        },
      },
    },
  },
  };
}

export const architectReviewSchema = createReviewSchema();

export const independentReviewSchema = {
  type: "object",
  additionalProperties: false,
  required: ["result", "summary", "blocking_findings", "optional_suggestions"],
  properties: {
    result: { enum: ["PASS", "REJECT", "BLOCKED_UNVERIFIABLE"] },
    summary: { type: "string" },
    blocking_findings: { type: "array", items: { type: "string" } },
    optional_suggestions: { type: "array", items: { type: "string" } },
  },
};

export function parseArchitectReview(text) {
  const value = parseJsonObject(text, "architect review");
  const results = new Set(["APPROVE", "REQUEST_CHANGES", "NEEDS_PRODUCT_DECISION", "NEEDS_ARCHITECTURE_DECISION"]);
  if (!results.has(value.result)) throw new Error("architect review has an invalid result");
  if (typeof value.summary !== "string" || !value.summary.trim()) throw new Error("architect review requires a summary");
  if (!Array.isArray(value.contract_decisions) || !Array.isArray(value.concerns) || !Array.isArray(value.artifact_operations)) {
    throw new Error("architect review requires contract_decisions, concerns, and artifact_operations arrays");
  }
  return value;
}

export function parseIndependentReview(text, provider = "independent reviewer") {
  let envelope;
  try {
    envelope = parseJsonObject(text, `${provider} output`);
  } catch (error) {
    const fencedObjects = [...text.matchAll(/```json\s*([\s\S]*?)```/gi)];
    if (fencedObjects.length !== 1) throw error;
    envelope = parseJsonObject(fencedObjects[0][1].trim(), `${provider} fenced report`);
  }
  const candidates = [envelope.response, envelope.result, envelope.content, envelope.output, envelope.text];
  let report = envelope;
  for (const candidate of candidates) {
    if (candidate && typeof candidate === "object" && !Array.isArray(candidate)) {
      report = candidate;
      break;
    }
    if (typeof candidate === "string") {
      try {
        report = parseJsonObject(candidate, `${provider} report`);
        break;
      } catch {
        // Continue through known envelope fields before rejecting the report.
      }
    }
  }
  if (!new Set(["PASS", "REJECT", "BLOCKED_UNVERIFIABLE"]).has(report.result)) {
    throw new Error(`${provider} report has an invalid result`);
  }
  if (typeof report.summary !== "string" || !report.summary.trim() || !Array.isArray(report.blocking_findings) || !Array.isArray(report.optional_suggestions)) {
    throw new Error(`${provider} report requires summary, blocking_findings, and optional_suggestions`);
  }
  if (report.result === "PASS" && report.blocking_findings.length) throw new Error(`${provider} PASS cannot contain blocking findings`);
  if (report.result === "REJECT" && !report.blocking_findings.length) throw new Error(`${provider} REJECT requires blocking findings`);
  return report;
}

// Compatibility parser for immutable historical Qwen evidence and the V0.1 runner.
export function parseQwenReport(text) {
  let envelope;
  try {
    envelope = parseJsonObject(text, "Qwen output");
  } catch (error) {
    const fencedObjects = [...text.matchAll(/```json\s*([\s\S]*?)```/gi)];
    if (fencedObjects.length !== 1) throw error;
    envelope = parseJsonObject(fencedObjects[0][1].trim(), "Qwen fenced report");
  }
  const candidates = [envelope.response, envelope.result, envelope.content, envelope.output, envelope.text];
  let report = envelope;
  for (const candidate of candidates) {
    if (candidate && typeof candidate === "object" && !Array.isArray(candidate)) { report = candidate; break; }
    if (typeof candidate === "string") {
      try { report = parseJsonObject(candidate, "Qwen report"); break; } catch {}
    }
  }
  if (!new Set(["PASS", "REQUEST_CHANGES", "NEEDS_PRODUCT_DECISION", "NEEDS_ARCHITECTURE_DECISION"]).has(report.result)) throw new Error("Qwen report has an invalid result");
  if (typeof report.summary !== "string" || !report.summary.trim() || !Array.isArray(report.failures)) throw new Error("Qwen report requires summary and failures");
  return report;
}

function commandResult(command, args, options = {}) {
  const result = spawnSync(command, args, {
    cwd: options.cwd,
    encoding: "utf8",
    timeout: options.timeoutMs ?? 30_000,
    env: process.env,
  });
  return {
    ok: result.status === 0,
    exitCode: result.status,
    stdout: result.stdout?.trim() ?? "",
    stderr: result.stderr?.trim() ?? "",
    error: result.error?.message,
  };
}

export class AgentAdapter {
  constructor(name, config) {
    this.name = name;
    this.config = config;
    this.runs = new Map();
  }

  healthcheck() {
    throw new Error("healthcheck() must be implemented");
  }

  async run() {
    throw new Error("run() must be implemented");
  }

  qualifyRuntime() {
    return { runtime_qualification_result: "PASS", approval_mode: "default" };
  }

  cancel(runId) {
    const process = this.runs.get(runId);
    if (!process) return false;
    process.kill("SIGTERM");
    this.runs.delete(runId);
    return true;
  }

  normalizeResult(raw) {
    return {
      provider: this.name,
      ok: raw.ok,
      exit_code: raw.exitCode ?? null,
      stdout: raw.stdout ?? "",
      stderr: raw.stderr ?? "",
      raw_response: raw.raw_response ?? null,
      invocation_id: raw.invocation_id ?? null,
      artifact_operations: raw.artifact_operations ?? [],
      structured_output: raw.structured_output ?? null,
      telemetry: raw.telemetry ?? null,
    };
  }
}

export class CodexAdapter extends AgentAdapter {
  healthcheck() {
    const version = commandResult(this.config.executable, ["--version"]);
    const auth = version.ok ? commandResult(this.config.executable, ["login", "status"]) : { ok: false };
    return { cli: version.ok, authenticated: auth.ok, detail: version.ok ? `${version.stdout}; ${auth.stdout || auth.stderr}` : version.error || version.stderr };
  }

  async run(task, context, worktree) {
    const timeoutMs = task.execution.timeout_minutes * 60_000;
    const raw = commandResult(
      this.config.executable,
      [...this.config.command, context],
      { cwd: worktree, timeoutMs },
    );
    const result = this.normalizeResult(raw);
    if (result.stdout.includes("[API Error:")) result.ok = false;
    return result;
  }
}

export class QwenAdapter extends AgentAdapter {
  healthcheck() {
    const version = commandResult(this.config.executable, ["--version"]);
    const authConfigured = Boolean(
      process.env.BAILIAN_CODING_PLAN_API_KEY ||
        process.env.BAILIAN_TOKEN_PLAN_API_KEY ||
        process.env.QWEN_API_KEY ||
        process.env.DASHSCOPE_API_KEY ||
        process.env.OPENAI_API_KEY ||
        existsSync(join(process.env.HOME ?? "", ".qwen", "settings.json")),
    );
    return { cli: version.ok, authenticated: version.ok && authConfigured, detail: version.ok ? `${version.stdout}; ${authConfigured ? "authentication configured" : "authentication missing"}` : version.error || version.stderr };
  }

  async run(task, context, worktree) {
    const implementation = new Set(["backend", "data", "frontend", "implementation"]).has(task.role.primary);
    const toolPolicy = implementation ? [] : ["--exclude-tools", "shell,write,edit"];
    const raw = commandResult(
      this.config.executable,
      [
        "-p",
        context,
        "--output-format",
        this.config.output_format,
        "--approval-mode",
        implementation ? this.config.implementation_approval_mode : this.config.review_approval_mode,
        "--max-wall-time",
        `${task.execution.timeout_minutes}m`,
        "--max-session-turns",
        String(resolveQwenMaxSessionTurns(task, this.config)),
        "--max-tool-calls",
        String(resolveQwenMaxToolCalls(task, this.config)),
        ...toolPolicy,
      ],
      { cwd: worktree, timeoutMs: task.execution.timeout_minutes * 60_000 },
    );
    const result = this.normalizeResult(raw);
    const parsedTelemetry = parseQwenExecutionTelemetry(`${raw.stdout ?? ""}\n${raw.stderr ?? ""}`);
    result.telemetry = {
      provider: this.name,
      provider_cli_version: this.healthcheck().detail?.split(";")[0] ?? null,
      session_turn_limit: resolveQwenMaxSessionTurns(task, this.config),
      session_turns_used: parsedTelemetry.session_turns_used,
      tool_call_limit: resolveQwenMaxToolCalls(task, this.config),
      tool_calls_used: parsedTelemetry.tool_calls_used,
      tool_calls_used_source: parsedTelemetry.tool_calls_used_source,
      last_tool_call: parsedTelemetry.last_tool_call,
      per_call_trace: parsedTelemetry.per_call_trace,
      telemetry_source: parsedTelemetry.telemetry_source,
      termination_reason: parsedTelemetry.termination_reason,
      approval_mode: implementation ? this.config.implementation_approval_mode : this.config.review_approval_mode,
      runtime_qualification_result: null,
    };
    if (result.stdout.includes("[API Error:")) result.ok = false;
    return result;
  }

  qualifyRuntime(task) {
    const limits = {
      ...validateRuntimeConfig("qwen", this.config),
      max_session_turns: resolveQwenMaxSessionTurns(task, this.config),
      max_tool_calls: resolveQwenMaxToolCalls(task, this.config),
    };
    return qualifyTemporaryWorkspace({
      provider: "qwen",
      executable: this.config.executable,
      approvalMode: this.config.implementation_approval_mode,
      maxSessionTurns: limits.max_session_turns,
      maxToolCalls: limits.max_tool_calls,
      timeoutMs: Math.min(task.execution.timeout_minutes * 60_000, 180_000),
      runProvider: ({ cwd, prompt, approvalMode, maxSessionTurns, maxToolCalls, timeoutMs }) => commandResult(
        this.config.executable,
        ["-p", prompt, "--output-format", this.config.output_format, "--approval-mode", approvalMode, "--max-wall-time", Math.ceil(timeoutMs / 1000) + "s", "--max-session-turns", String(maxSessionTurns), "--max-tool-calls", String(maxToolCalls)],
        { cwd, timeoutMs },
      ),
    });
  }
}

export class GrokAdapter extends AgentAdapter {
  async qualifyRuntime(task) {
    if (task.role?.primary === "reviewer") return { provider: "grok", runtime_qualification_result: "PASS", approval_mode: "api_restricted_artifact_only" };
    if (!process.env.XAI_API_KEY || !process.env.XAI_MODEL) throw Object.assign(new Error("Grok BUILD runtime requires XAI_API_KEY and XAI_MODEL"), { classification: "PROVIDER_RUNTIME_INCOMPATIBLE", telemetry: { provider: "grok", provider_cli_version: "xAI Responses API", approval_mode: "brokered_worktree_tools", runtime_qualification_result: "FAIL", termination_reason: "credentials_unavailable" } });
    const result = await qualifyGrokTemporaryWorkspace({ config: this.config, maxSessionTurns: this.config.max_session_turns ?? GROK_BUILD_DEFAULT_MAX_SESSION_TURNS, maxToolCalls: this.config.max_tool_calls ?? GROK_BUILD_DEFAULT_MAX_TOOL_CALLS, timeoutMs: (this.config.default_timeout_minutes ?? 20) * 60_000 });
    if (!result.ok) throw Object.assign(new Error(result.stderr || "Grok BUILD runtime qualification failed"), { classification: "PROVIDER_RUNTIME_INCOMPATIBLE", telemetry: result.telemetry });
    return result.telemetry;
  }

  healthcheck() {
    const authenticated = Boolean(process.env.XAI_API_KEY && process.env.XAI_MODEL);
    return { cli: true, authenticated, detail: authenticated ? "xAI API environment configured" : "XAI_API_KEY or XAI_MODEL missing" };
  }

  async run(task, context, worktree) {
    if (task.role?.primary !== "reviewer") {
      return this.normalizeResult(await runGrokBuildToolLoop({ prompt: context, cwd: worktree, task, config: this.config, maxSessionTurns: task.execution.max_session_turns ?? this.config.max_session_turns ?? GROK_BUILD_DEFAULT_MAX_SESSION_TURNS, maxToolCalls: task.execution.max_tool_calls ?? this.config.max_tool_calls ?? GROK_BUILD_DEFAULT_MAX_TOOL_CALLS, timeoutMs: Math.min(task.execution.timeout_minutes * 60_000, 180_000), allowCommit: false }));
    }
    const baseUrl = process.env.XAI_BASE_URL || this.config.default_base_url;
    const controller = new AbortController();
    const runId = `${task.id}-${Date.now()}`;
    this.runs.set(runId, { kill: () => controller.abort() });
    const timeout = setTimeout(() => controller.abort(), task.execution.timeout_minutes * 60_000);
    try {
      const reviewSchema = task.type === "review" ? independentReviewSchema : createReviewSchema();
      let response;
      try {
        response = await fetch(`${baseUrl}${this.config.endpoint}`, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${process.env.XAI_API_KEY}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          model: process.env.XAI_MODEL,
          input: context,
          stream: true,
          reasoning: { effort: "medium" },
          max_output_tokens: 6_000,
          text: {
            format: { type: "json_schema", name: task.type === "review" ? "independent_review" : "architect_review", strict: true, schema: reviewSchema },
          },
        }),
        signal: controller.signal,
        });
      } catch (error) {
        return this.normalizeResult({ ok: false, exitCode: 1, stdout: "", stderr: formatFetchError(error), invocation_id: runId });
      }
      if (!response.ok) {
        const raw = await response.text();
        return this.normalizeResult({ ok: false, exitCode: 1, stdout: "", stderr: raw, raw_response: raw, invocation_id: runId });
      }
      let stream;
      try {
        stream = await readResponsesStream(response.body);
      } catch (error) {
        return this.normalizeResult({ ok: false, exitCode: 1, stdout: "", stderr: formatFetchError(error), raw_response: error.raw ?? "", invocation_id: runId });
      }
      const outputText = stream.text;
      const structured = task.type === "review" ? parseIndependentReview(outputText, "Grok") : parseArchitectReview(outputText);
      return this.normalizeResult({
        ok: true,
        exitCode: 0,
        stdout: outputText,
        stderr: "",
        raw_response: stream.raw,
        invocation_id: runId,
        structured_output: structured,
        artifact_operations: structured.artifact_operations,
      });
    } finally {
      clearTimeout(timeout);
      this.runs.delete(runId);
    }
  }
}

export function createAdapters(providerConfig) {
  return {
    codex: new CodexAdapter("codex", providerConfig.codex),
    grok: new GrokAdapter("grok", providerConfig.grok),
    qwen: new QwenAdapter("qwen", providerConfig.qwen),
  };
}
