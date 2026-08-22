export const terminalDependencyStates = new Set(["INTEGRATED", "DONE"]);

export const transitions = {
  PENDING: ["READY", "BLOCKED_PROVIDER", "BLOCKED_SCOPE"],
  READY: ["RUNNING", "BLOCKED_PROVIDER", "BLOCKED_PROVIDER_BUDGET"],
  RUNNING: ["VALIDATING", "NEEDS_PRODUCT_DECISION", "NEEDS_ARCHITECTURE_DECISION", "BLOCKED_PROVIDER", "BLOCKED_PROVIDER_BUDGET", "BLOCKED_SCOPE"],
  VALIDATING: ["COMPLETED", "REPAIRING", "BLOCKED_SCOPE", "BLOCKED_CI"],
  COMPLETED: ["INTEGRATED", "BLOCKED_INTEGRATION_CONFLICT"],
  INTEGRATED: ["DONE", "NEEDS_HUMAN_APPROVAL"],
  REPAIRING: ["RUNNING", "BLOCKED_REPAIR_LIMIT", "BLOCKED_SCOPE"],
  NEEDS_HUMAN_APPROVAL: ["DONE", "READY"],
  NEEDS_PRODUCT_DECISION: ["READY"],
  NEEDS_ARCHITECTURE_DECISION: ["READY"],
  BLOCKED_PROVIDER: ["READY"],
  BLOCKED_PROVIDER_BUDGET: ["READY"],
  BLOCKED_CI: ["READY"],
  BLOCKED_SCOPE: ["READY"],
  BLOCKED_INTEGRATION_CONFLICT: ["READY"],
  BLOCKED_REPAIR_LIMIT: ["NEEDS_HUMAN_APPROVAL"],
  DONE: [],
};

export function transition(current, next) {
  if (!transitions[current]?.includes(next)) throw new Error(`Invalid pipeline transition: ${current} -> ${next}`);
  return next;
}

export function readyTaskIds(tasks, taskStates) {
  return tasks
    .filter((task) => {
      if (taskStates[task.id] !== "PENDING") return false;
      return task.dependencies.every((dependency) => terminalDependencyStates.has(taskStates[dependency]));
    })
    .map((task) => task.id);
}

export class RepairController {
  constructor(maxAttempts = 2) {
    this.maxAttempts = maxAttempts;
  }

  recordFailure(currentAttempts, bug) {
    const attempts = currentAttempts + 1;
    return {
      attempts,
      state: attempts >= this.maxAttempts ? "BLOCKED_REPAIR_LIMIT" : "REPAIRING",
      bug: {
        type: "BUG_ARTIFACT",
        task_id: bug.task_id,
        summary: bug.summary,
        acceptance_failure: bug.acceptance_failure,
        scope_expansion_allowed: false,
      },
    };
  }
}
