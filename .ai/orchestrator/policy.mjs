import { isAbsolute, matchesGlob, posix, resolve } from "node:path";

export function normalizeRepoPath(rawPath) {
  if (typeof rawPath !== "string" || rawPath.length === 0 || rawPath.includes("\0") || rawPath.includes("\\")) {
    throw new Error("Artifact path must be a non-empty POSIX repository path");
  }
  if (isAbsolute(rawPath)) throw new Error("Absolute artifact paths are forbidden");
  const normalized = posix.normalize(rawPath);
  if (normalized === ".." || normalized.startsWith("../") || normalized !== rawPath) {
    throw new Error(`Unsafe or non-normalized artifact path: ${rawPath}`);
  }
  return normalized;
}

function matchesAny(path, patterns = []) {
  return patterns.some((pattern) => matchesGlob(path, pattern));
}

export function validateChangedPaths(task, changedPaths) {
  const allowed = [...task.scope.allowed, ...(task.scope.generated ?? [])];
  const violations = [];
  for (const rawPath of changedPaths) {
    try {
      const path = normalizeRepoPath(rawPath);
      const explicitlyAllowed = matchesAny(path, allowed);
      // A repair may intentionally use a broad deny pattern while naming one
      // exact target. Explicit allow-list membership wins for that target;
      // every other path remains rejected by the allow-list check.
      if (!explicitlyAllowed) violations.push(rawPath);
    } catch {
      violations.push(rawPath);
    }
  }
  return { ok: violations.length === 0, violations };
}

export function validateGrokArtifactOperations(task, operations) {
  if (!Array.isArray(operations) || operations.length === 0) return { ok: false, shell_access: false };
  const sourceAllowed = operations.every((operation) => {
    if (!operation || !["create", "update"].includes(operation.operation)) return false;
    if (typeof operation.content !== "string" || operation.content.length === 0 || operation.content.length > 100_000) return false;
    try {
      const path = normalizeRepoPath(operation.path);
      if (!path.match(/^(specs|docs|\.ai\/artifacts)\//)) return false;
      return validateChangedPaths(task, [path]).ok;
    } catch {
      return false;
    }
  });
  return { ok: sourceAllowed, shell_access: false };
}

export function resolveArtifactPath(repoRoot, artifactPath) {
  const normalized = normalizeRepoPath(artifactPath);
  const root = resolve(repoRoot);
  const target = resolve(root, normalized);
  if (!target.startsWith(`${root}/`)) throw new Error(`Artifact escapes repository: ${artifactPath}`);
  return target;
}
