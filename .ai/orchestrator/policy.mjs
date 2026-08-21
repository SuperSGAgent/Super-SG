function globRegex(glob) {
  const escaped = glob.replace(/[.+^${}()|[\]\\]/g, "\\$&");
  return new RegExp(`^${escaped.replaceAll("**", ".*").replaceAll("*", "[^/]*")}$`);
}

function matchesAny(path, patterns = []) {
  return patterns.some((pattern) => globRegex(pattern).test(path));
}

export function validateChangedPaths(task, changedPaths) {
  const allowed = [...task.scope.allowed, ...(task.scope.generated ?? [])];
  const violations = changedPaths.filter(
    (path) => !matchesAny(path, allowed) || matchesAny(path, task.scope.forbidden),
  );
  return { ok: violations.length === 0, violations };
}

export function validateGrokArtifactOperations(task, operations) {
  const sourceAllowed = operations.every((operation) => {
    if (!["create", "update"].includes(operation.operation)) return false;
    if (!operation.path.match(/^(specs|docs|\.ai\/artifacts)\//)) return false;
    return validateChangedPaths(task, [operation.path]).ok;
  });
  return { ok: sourceAllowed, shell_access: false };
}
