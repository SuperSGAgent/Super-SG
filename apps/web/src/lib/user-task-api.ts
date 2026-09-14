const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
const API_TOKEN = process.env.NEXT_PUBLIC_API_TOKEN;

export type UserTaskType = "find_home" | "list_property";
export type UserTaskStatus = "active" | "completed" | "archived";
export type TaskConversationMessage = { id: string; sequence: number; role: "user" | "assistant"; content: string };

export type UserTask<TState extends Record<string, unknown> = Record<string, unknown>> = {
  id: string;
  taskType: UserTaskType;
  status: UserTaskStatus;
  title: string;
  state: TState;
  revision: number;
  createdAt: string;
  updatedAt: string;
  lastActivityAt: string;
  preferenceState: Record<string, unknown>;
  preferenceRevision: number;
  conversationTurnSequence: number;
  conversationMessages: TaskConversationMessage[];
  preferenceConstraints: Array<{ kind: string; label: string; value: string; strength: "hard" | "soft"; numericValue?: number; field?: string; sourceMessageId?: string }>;
};

type ApiTask = {
  id: string;
  task_type: UserTaskType;
  status: UserTaskStatus;
  title: string;
  state: Record<string, unknown>;
  revision: number;
  created_at: string;
  updated_at: string;
  last_activity_at: string;
  preference_state?: Record<string, unknown>;
  preference_revision?: number;
  conversation_turn_sequence?: number;
  conversation_messages?: Array<{ id: string; sequence: number; role: "user" | "assistant"; content: string }>;
  preference_constraints?: Array<{ kind: string; label: string; value: string; strength: "hard" | "soft"; numericValue?: number; field?: string; sourceMessageId?: string }>;
};

export class UserTaskApiError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
  get isUnauthorized() { return this.status === 401 || this.status === 403; }
  get isConflict() { return this.status === 409; }
}

function headers() {
  if (!API_TOKEN) throw new UserTaskApiError(401, "Sign in to save and restore your tasks.");
  return { Authorization: `Bearer ${API_TOKEN}`, "Content-Type": "application/json" };
}

async function request(path: string, init?: RequestInit) {
  const response = await fetch(`${API_BASE_URL}${path}`, init);
  if (!response.ok) {
    let message = `Task history is unavailable (${response.status}).`;
    try {
      const payload = await response.json() as { detail?: { code?: string } };
      if (payload.detail?.code === "USER_TASK.REVISION_CONFLICT") message = "This task changed in another tab. Reload it before continuing.";
    } catch { /* Keep the bounded status message. */ }
    throw new UserTaskApiError(response.status, message);
  }
  return response.json() as Promise<ApiTask | { items: ApiTask[] }>;
}

function normalize<TState extends Record<string, unknown>>(task: ApiTask): UserTask<TState> {
  return {
    id: task.id,
    taskType: task.task_type,
    status: task.status,
    title: task.title,
    state: task.state as TState,
    revision: task.revision,
    createdAt: task.created_at,
    updatedAt: task.updated_at,
    lastActivityAt: task.last_activity_at,
    preferenceState: task.preference_state ?? {},
    preferenceRevision: task.preference_revision ?? 0,
    conversationTurnSequence: task.conversation_turn_sequence ?? 0,
    conversationMessages: task.conversation_messages ?? [],
    preferenceConstraints: task.preference_constraints ?? [],
  };
}

export async function createUserTask<TState extends Record<string, unknown>>(taskType: UserTaskType, title: string, state: TState) {
  const task = await request("/api/v1/user-tasks", {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({ task_type: taskType, title, state }),
  }) as ApiTask;
  return normalize<TState>(task);
}

export async function getUserTask<TState extends Record<string, unknown>>(taskId: string) {
  return normalize<TState>(await request(`/api/v1/user-tasks/${encodeURIComponent(taskId)}`, { headers: headers() }) as ApiTask);
}

export async function listUserTasks(taskType?: UserTaskType, status?: UserTaskStatus) {
  const query = new URLSearchParams();
  if (taskType) query.set("task_type", taskType);
  if (status) query.set("status", status);
  const suffix = query.size ? `?${query.toString()}` : "";
  const payload = await request(`/api/v1/user-tasks${suffix}`, { headers: headers() }) as { items: ApiTask[] };
  return payload.items.map((task) => normalize(task));
}

export async function updateUserTask<TState extends Record<string, unknown>>(
  task: Pick<UserTask<TState>, "id" | "revision">,
  state: TState,
  options: { title?: string; status?: UserTaskStatus } = {},
) {
  const updated = await request(`/api/v1/user-tasks/${encodeURIComponent(task.id)}`, {
    method: "PUT",
    headers: headers(),
    body: JSON.stringify({
      state,
      expected_revision: task.revision,
      ...(options.title ? { title: options.title } : {}),
      ...(options.status ? { status: options.status } : {}),
    }),
  }) as ApiTask;
  return normalize<TState>(updated);
}
