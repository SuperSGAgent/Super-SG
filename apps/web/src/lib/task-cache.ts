import type { UserTask, UserTaskType } from "@/lib/user-task-api";

const CACHE_VERSION = 1;
const WORKSPACE_MODE_KEY = "super-sg-workspace-mode:v1";

type CachedTask<TState> = {
  version: number;
  taskId: string | null;
  revision: number | null;
  savedAt: string;
  state: TState;
};

function cacheKey(taskType: UserTaskType) {
  return `super-sg-task-cache:v${CACHE_VERSION}:${taskType}`;
}

export function loadTaskCache<TState>(taskType: UserTaskType): CachedTask<TState> | null {
  try {
    const raw = window.localStorage.getItem(cacheKey(taskType));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as CachedTask<TState>;
    if (parsed.version !== CACHE_VERSION || !parsed.state) return null;
    return parsed;
  } catch { return null; }
}

export function saveTaskCache<TState>(taskType: UserTaskType, state: TState, task?: Pick<UserTask, "id" | "revision"> | null) {
  const cached: CachedTask<TState> = {
    version: CACHE_VERSION,
    taskId: task?.id ?? null,
    revision: task?.revision ?? null,
    savedAt: new Date().toISOString(),
    state,
  };
  window.localStorage.setItem(cacheKey(taskType), JSON.stringify(cached));
}

export function clearTaskCache(taskType: UserTaskType) {
  window.localStorage.removeItem(cacheKey(taskType));
}

export function activateUserTask(task: Pick<UserTask, "id" | "revision" | "taskType" | "state">) {
  saveTaskCache(task.taskType, task.state, task);
  saveWorkspaceMode(task.taskType);
}

export function loadWorkspaceMode(): UserTaskType | null {
  const value = window.localStorage.getItem(WORKSPACE_MODE_KEY);
  return value === "find_home" || value === "list_property" ? value : null;
}

export function saveWorkspaceMode(mode: UserTaskType | null) {
  if (mode) window.localStorage.setItem(WORKSPACE_MODE_KEY, mode);
  else window.localStorage.removeItem(WORKSPACE_MODE_KEY);
}
