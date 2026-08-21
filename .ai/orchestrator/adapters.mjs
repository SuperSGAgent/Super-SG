import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { join } from "node:path";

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
      artifact_operations: raw.artifact_operations ?? [],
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
    const raw = commandResult(
      this.config.executable,
      [
        "-p",
        context,
        "--output-format",
        this.config.output_format,
        "--approval-mode",
        this.config.approval_mode,
        "--max-wall-time",
        `${task.execution.timeout_minutes}m`,
        "--max-session-turns",
        String(this.config.max_session_turns),
        "--max-tool-calls",
        String(this.config.max_tool_calls),
        "--exclude-tools",
        "shell,write,edit",
      ],
      { cwd: worktree, timeoutMs: task.execution.timeout_minutes * 60_000 },
    );
    const result = this.normalizeResult(raw);
    if (result.stdout.includes("[API Error:")) result.ok = false;
    return result;
  }
}

export class GrokAdapter extends AgentAdapter {
  healthcheck() {
    const authenticated = Boolean(process.env.XAI_API_KEY && process.env.XAI_MODEL);
    return { cli: true, authenticated, detail: authenticated ? "xAI API environment configured" : "XAI_API_KEY or XAI_MODEL missing" };
  }

  async run(task, context) {
    const baseUrl = process.env.XAI_BASE_URL || this.config.default_base_url;
    const controller = new AbortController();
    const runId = `${task.id}-${Date.now()}`;
    this.runs.set(runId, { kill: () => controller.abort() });
    const timeout = setTimeout(() => controller.abort(), task.execution.timeout_minutes * 60_000);
    try {
      const response = await fetch(`${baseUrl}${this.config.endpoint}`, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${process.env.XAI_API_KEY}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          model: process.env.XAI_MODEL,
          input: context,
        }),
        signal: controller.signal,
      });
      const body = await response.text();
      return this.normalizeResult({ ok: response.ok, exitCode: response.ok ? 0 : 1, stdout: body, stderr: response.ok ? "" : body });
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
