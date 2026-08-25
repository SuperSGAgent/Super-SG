import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, relative, resolve } from "node:path";
import { validateChangedPaths } from "./policy.mjs";

export const GROK_BUILD_DEFAULT_MAX_SESSION_TURNS = 20;
export const GROK_BUILD_DEFAULT_MAX_TOOL_CALLS = 60;

function fail(message) { throw new Error(message); }

function relativePath(root, raw) {
  if (typeof raw !== "string" || !raw || raw.includes("\\") || raw.includes("\0")) fail("path must be a non-empty POSIX relative path");
  const normalized = raw.replace(/^\.\//, "");
  if (!normalized || normalized === "." || normalized.startsWith("/") || normalized === ".." || normalized.startsWith("../") || normalized.includes("/../")) fail("path escapes the worktree");
  const target = resolve(root, normalized);
  if (target !== resolve(root) && !target.startsWith(`${resolve(root)}/`)) fail("path escapes the worktree");
  return normalized;
}

function scopedPath(root, raw, task, writable = false) {
  const path = relativePath(root, raw);
  if (writable && task && !validateChangedPaths(task, [path]).ok) fail(`path is outside task scope: ${path}`);
  return join(root, path);
}

function git(cwd, args) {
  return execFileSync("git", args, { cwd, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], timeout: 30_000 }).trim();
}

function shell(cwd, command) {
  if (typeof command !== "string" || !command.trim()) fail("shell command is required");
  if (/[;&|`$]|\n|\r|(^|\s)(?:cd|pwd|env|printenv|export|curl|wget|ssh|scp|rm|sudo)(\s|$)|\.\.(?:\/|$)|(^|\s)\//.test(command)) fail("shell command is not allowed by the Grok worktree policy");
  if (!/^(git\s+(?:status|diff)(?:\s|$)|(?:node|npm|npx|pnpm|yarn|pytest|python(?:3)?\s+-m\s+pytest|uv\s+run\s+pytest)(?:\s|$))/.test(command.trim())) fail("shell command is outside the allowlist");
  return execFileSync("/bin/sh", ["-lc", command], { cwd, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], timeout: 120_000 }).trim();
}

export const grokBuildTools = [
  { type: "function", name: "list_files", description: "List entries in a relative worktree directory.", parameters: { type: "object", properties: { path: { type: "string" } }, required: ["path"] } },
  { type: "function", name: "read_file", description: "Read a UTF-8 file in the worktree.", parameters: { type: "object", properties: { path: { type: "string" } }, required: ["path"] } },
  { type: "function", name: "write_file", description: "Create or replace a task-scoped UTF-8 file.", parameters: { type: "object", properties: { path: { type: "string" }, content: { type: "string" } }, required: ["path", "content"] } },
  { type: "function", name: "edit_file", description: "Replace one exact string in a task-scoped UTF-8 file.", parameters: { type: "object", properties: { path: { type: "string" }, old_text: { type: "string" }, new_text: { type: "string" } }, required: ["path", "old_text", "new_text"] } },
  { type: "function", name: "run_shell_command", description: "Run an allowlisted non-interactive command in the worktree.", parameters: { type: "object", properties: { command: { type: "string" } }, required: ["command"] } },
  { type: "function", name: "git_status", description: "Run git status in the worktree.", parameters: { type: "object", properties: {} } },
  { type: "function", name: "git_diff", description: "Run git diff for the worktree.", parameters: { type: "object", properties: { path: { type: "string" } } } },
  { type: "function", name: "commit_candidate", description: "Create a candidate commit in a qualification-only workspace.", parameters: { type: "object", properties: { message: { type: "string" } }, required: ["message"] } },
];

export function executeGrokTool(name, args, { cwd, task = null, allowCommit = false } = {}) {
  const input = args ?? {};
  if (name === "list_files") {
    const path = scopedPath(cwd, input.path, task);
    return readdirSync(path, { withFileTypes: true }).map((entry) => `${entry.name}${entry.isDirectory() ? "/" : ""}`).sort();
  }
  if (name === "read_file") {
    const path = scopedPath(cwd, input.path, task);
    if (statSync(path).size > 500_000) fail("file is too large");
    return readFileSync(path, "utf8");
  }
  if (name === "write_file") {
    if (typeof input.content !== "string" || input.content.length > 500_000) fail("file content is too large");
    const path = scopedPath(cwd, input.path, task, true);
    mkdirSync(dirname(path), { recursive: true });
    writeFileSync(path, input.content);
    return { ok: true, path: relative(cwd, path) };
  }
  if (name === "edit_file") {
    const path = scopedPath(cwd, input.path, task, true);
    const current = readFileSync(path, "utf8");
    if (typeof input.old_text !== "string" || !input.old_text || !current.includes(input.old_text)) fail("exact edit target was not found");
    if (current.indexOf(input.old_text) !== current.lastIndexOf(input.old_text)) fail("edit target is not unique");
    const next = current.replace(input.old_text, input.new_text ?? "");
    if (next.length > 500_000) fail("file content is too large");
    writeFileSync(path, next);
    return { ok: true, path: relative(cwd, path) };
  }
  if (name === "run_shell_command") return shell(cwd, input.command);
  if (name === "git_status") return git(cwd, ["status", "--short"]);
  if (name === "git_diff") return git(cwd, ["diff", "--", input.path ? relativePath(cwd, input.path) : "."]);
  if (name === "commit_candidate") {
    if (!allowCommit) fail("provider cannot create commits; runner owns candidate integration");
    if (typeof input.message !== "string" || !input.message.trim()) fail("commit message is required");
    git(cwd, ["add", "--", "."]);
    return git(cwd, ["commit", "-m", input.message.trim()]);
  }
  fail(`unknown Grok tool: ${name}`);
}

function outputText(body) {
  if (typeof body?.output_text === "string" && body.output_text.trim()) return body.output_text.trim();
  return (body?.output ?? []).flatMap((item) => item.type === "message" ? (item.content ?? []).map((part) => part.text ?? "") : []).join("\n").trim();
}

export async function runGrokBuildToolLoop({ prompt, cwd, task = null, config, timeoutMs = 180_000, maxSessionTurns = GROK_BUILD_DEFAULT_MAX_SESSION_TURNS, maxToolCalls = GROK_BUILD_DEFAULT_MAX_TOOL_CALLS, allowCommit = false } = {}) {
  const telemetry = { provider: "grok", provider_cli_version: "xAI Responses API", session_turn_limit: maxSessionTurns, session_turns_used: 0, tool_call_limit: maxToolCalls, tool_calls_used: 0, last_tool_call: null, termination_reason: null, approval_mode: "brokered_worktree_tools", runtime_qualification_result: null, per_call_trace: [] };
  const baseUrl = process.env.XAI_BASE_URL || config.default_base_url;
  const headers = { Authorization: `Bearer ${process.env.XAI_API_KEY}`, "Content-Type": "application/json" };
  let input = [{ role: "user", content: prompt }];
  let previousResponseId;
  const started = Date.now();
  try {
    for (let turn = 1; turn <= maxSessionTurns; turn += 1) {
      if (Date.now() - started > timeoutMs) throw new Error("Grok runtime timed out");
      telemetry.session_turns_used = turn;
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), Math.max(1_000, timeoutMs - (Date.now() - started)));
      let response;
      try {
        response = await fetch(`${baseUrl}${config.endpoint}`, { method: "POST", headers, body: JSON.stringify({ model: process.env.XAI_MODEL, input, tools: grokBuildTools, tool_choice: "auto", parallel_tool_calls: false, max_output_tokens: 8_000, ...(previousResponseId ? { previous_response_id: previousResponseId } : {}) }), signal: controller.signal });
      } finally { clearTimeout(timer); }
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body?.error?.message || `xAI Responses API HTTP ${response.status}`);
      previousResponseId = body.id;
      const calls = (body.output ?? []).filter((item) => item.type === "function_call");
      if (!calls.length) {
        telemetry.termination_reason = "completed";
        telemetry.runtime_qualification_result = "PASS";
        return { ok: true, stdout: outputText(body), stderr: "", invocation_id: body.id ?? null, telemetry };
      }
      const outputs = [];
      for (const call of calls) {
        telemetry.tool_calls_used += 1;
        telemetry.last_tool_call = call.name;
        telemetry.per_call_trace.push({ turn, tool: call.name });
        if (telemetry.tool_calls_used > maxToolCalls) throw new Error(`Grok tool-call budget exceeded: ${telemetry.tool_calls_used} > ${maxToolCalls}`);
        let result;
        try { result = executeGrokTool(call.name, JSON.parse(call.arguments || "{}"), { cwd, task, allowCommit }); }
        catch (error) { result = { error: error.message }; }
        outputs.push({ type: "function_call_output", call_id: call.call_id, output: JSON.stringify(result) });
      }
      input = outputs;
    }
    throw new Error(`Grok session-turn budget exceeded: ${maxSessionTurns}`);
  } catch (error) {
    telemetry.termination_reason = /budget|turn|limit/i.test(error.message) ? "budget_exhausted" : "provider_exit";
    return { ok: false, stdout: "", stderr: error.message, invocation_id: previousResponseId ?? null, telemetry };
  }
}

export async function qualifyGrokTemporaryWorkspace({ config, maxSessionTurns = GROK_BUILD_DEFAULT_MAX_SESSION_TURNS, maxToolCalls = GROK_BUILD_DEFAULT_MAX_TOOL_CALLS, timeoutMs = 180_000 } = {}) {
  const root = mkdtempSync(join(tmpdir(), "framework-runtime-grok-"));
  try {
    git(root, ["init", "-q"]);
    git(root, ["config", "user.email", "framework-runtime@example.invalid"]);
    git(root, ["config", "user.name", "Framework Runtime"]);
    writeFileSync(join(root, "input.txt"), "qualification-input\n");
    git(root, ["add", "input.txt"]);
    git(root, ["commit", "-qm", "seed Grok runtime workspace"]);
    const prompt = "Perform a bounded autonomous BUILD runtime smoke in the current temporary git workspace. Use only the provided tools and do not ask for approval or stdin. Inspect the workspace and read input.txt. Create test.js containing a passing Node test, run it with `node --test test.js`, create output.txt containing exactly runtime-ok, run git status and git diff, then call commit_candidate with message `qualification candidate`. Finish only after the candidate commit exists.";
    const result = await runGrokBuildToolLoop({ prompt, cwd: root, config, maxSessionTurns, maxToolCalls, timeoutMs, allowCommit: true });
    if (!result.ok) return { ...result, telemetry: { ...result.telemetry, runtime_qualification_result: "FAIL" } };
    const head = git(root, ["rev-parse", "HEAD"]);
    const output = readFileSync(join(root, "output.txt"), "utf8").trim();
    if (output !== "runtime-ok" || !head) return { ok: false, stdout: result.stdout, stderr: "Grok smoke assertions failed", telemetry: { ...result.telemetry, runtime_qualification_result: "FAIL", termination_reason: "smoke_assertion_failed" } };
    return { ...result, telemetry: { ...result.telemetry, runtime_qualification_result: "PASS", candidate_commit: head, smoke_operations: ["workspace_created", "read_file", "write_file", "shell_test", "git_status", "git_diff", "candidate_commit"] } };
  } finally { rmSync(root, { recursive: true, force: true }); }
}
