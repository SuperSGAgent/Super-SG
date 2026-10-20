import { authorizedUserFetch } from "@/lib/auth-client";

export type MemoryPreference = { field: string; value: unknown; strength: "hard" | "soft"; importance: string };
export type MemoryView = { revision: number; entries: Array<{ preference: MemoryPreference; source_task_id: string; saved_at: string }>; eligible: MemoryPreference[]; source_preference_revision: number | null };

async function request(path: string, init?: RequestInit): Promise<MemoryView> {
  const response = await authorizedUserFetch(`/api/v1/renter-memory${path}`, init);
  if (!response.ok) throw new Error(response.status === 409 ? "偏好或记忆已在另一处更新，请刷新后再操作。" : response.status === 403 ? "请登录账户后管理长期偏好。" : `长期偏好暂不可用（${response.status}），请刷新后重试。`);
  return response.json();
}
export function getRenterMemory(taskId?: string) { return request(taskId ? `?task_id=${encodeURIComponent(taskId)}` : ""); }
export function rememberPreferences(taskId: string, view: MemoryView, fields: string[]) {
  return request("", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ task_id: taskId, expected_revision: view.revision, expected_preference_revision: view.source_preference_revision, fields }) });
}
export function forgetPreferences(view: MemoryView, fields: string[]) {
  return request("/forget", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ expected_revision: view.revision, fields }) });
}
