const STATUSES = new Set(["DRAFT", "READY FOR HUMAN REVIEW", "READY FOR MERGE", "BLOCKED"]);

function concise(value, label) {
  const source = String(value ?? "");
  if (/\r|\n/.test(source)) throw new Error(`${label} must be one concise bullet, not raw multiline output`);
  const text = source.replace(/\s+/g, " ").trim();
  if (!text) throw new Error(`${label} must not be empty`);
  if (text.length > 300) throw new Error(`${label} must be concise (300 characters or fewer)`);
  return text;
}

function bullets(values, label) {
  if (!Array.isArray(values) || values.length === 0) throw new Error(`${label} requires at least one bullet`);
  return values.map((value, index) => `- ${concise(value, `${label}[${index}]`)}`).join("\n");
}

function statusSection(input) {
  const status = concise(input.status, "status");
  if (!STATUSES.has(status)) throw new Error(`Unsupported PR status: ${status}`);
  const lines = [`- **${status}**`];
  if (status === "BLOCKED") lines.push(`- Blocker: ${concise(input.blocker, "blocker")}`);
  else if (input.blocker) throw new Error("blocker is allowed only for BLOCKED PRs");
  return lines.join("\n");
}

function providerSummary(providerCalls = {}) {
  const providers = ["Codex", "Qwen", "Grok"];
  const counts = providers.map((provider) => {
    const value = providerCalls[provider.toLowerCase()] ?? 0;
    if (!Number.isInteger(value) || value < 0) throw new Error(`providerCalls.${provider.toLowerCase()} must be a non-negative integer`);
    return `${provider} ${value}`;
  });
  return `Provider calls: ${counts.join(" / ")}`;
}

function validationSection(validation, providerCalls) {
  const values = [...validation, providerSummary(providerCalls)];
  return bullets(values, "validation");
}

function section(title, body) {
  return `## ${title}\n\n${body}`;
}

function rejectMisplacedProviderCounts(input, fields) {
  for (const field of fields) {
    const values = Array.isArray(input[field]) ? input[field] : [input[field]];
    if (values.some((value) => /provider\s*calls?/i.test(String(value ?? "")))) {
      throw new Error("Provider-call counts belong only under Validation");
    }
  }
}

function rejectRepeatedStatus(input, fields) {
  const pattern = /\b(DRAFT|READY FOR HUMAN REVIEW|READY FOR MERGE|BLOCKED)\b/i;
  for (const field of fields) {
    const values = Array.isArray(input[field]) ? input[field] : [input[field]];
    if (values.some((value) => pattern.test(String(value ?? "")))) {
      throw new Error("PR status belongs only under Status");
    }
  }
}

export function renderFrameworkPr(input) {
  rejectMisplacedProviderCounts(input, ["why", "whatChanged", "scope", "blocker"]);
  rejectRepeatedStatus(input, ["why", "whatChanged", "validation", "scope"]);
  if (typeof input.applicationOrSpecImplementationTouched !== "boolean") {
    throw new Error("Framework PRs must declare applicationOrSpecImplementationTouched");
  }
  const scope = [
    ...input.scope,
    input.applicationOrSpecImplementationTouched
      ? "Application/SPEC implementation touched: YES"
      : "Application/SPEC implementation touched: NO",
  ];
  return [
    section("Why", bullets(input.why, "why")),
    section("What Changed", bullets(input.whatChanged, "whatChanged")),
    section("Validation", validationSection(input.validation, input.providerCalls)),
    section("Scope", bullets(scope, "scope")),
    section("Status", statusSection(input)),
  ].join("\n\n");
}

export function renderSpecPr(input) {
  rejectMisplacedProviderCounts(input, ["objective", "whatChanged", "contractCoverage", "scopeNonGoals", "blocker"]);
  rejectRepeatedStatus(input, ["objective", "whatChanged", "contractCoverage", "validation", "scopeNonGoals"]);
  return [
    section("Objective", bullets(input.objective, "objective")),
    section("What Changed", bullets(input.whatChanged, "whatChanged")),
    section("Contract Coverage", bullets(input.contractCoverage, "contractCoverage")),
    section("Validation", validationSection(input.validation, input.providerCalls)),
    section("Scope / Non-Goals", bullets(input.scopeNonGoals, "scopeNonGoals")),
    section("Status", statusSection(input)),
  ].join("\n\n");
}

export function renderPrDescription(type, input) {
  if (type === "framework") return renderFrameworkPr(input);
  if (type === "spec") return renderSpecPr(input);
  throw new Error(`Unsupported PR template type: ${type}`);
}
