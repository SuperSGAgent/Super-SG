import { authorizedUserFetch } from "@/lib/auth-client";

export type RejectedCandidate = { listing_id: string; source_title: string; reason: string | null; updated_at: string };
export type TaskFeedback = { task_id: string; preference_revision: number; feedback_revision: number; rejected: RejectedCandidate[]; liked: RejectedCandidate[]; replayed: boolean; applied_revision: number | null };
export type FeedbackInput = { client_request_id: string; listing_id: string; action: "reject" | "restore" | "explain" | "like" | "unlike"; expected_preference_revision: number; expected_feedback_revision: number; source_snapshot_id?: string; reason?: string };
async function request(taskId: string, input?: FeedbackInput): Promise<TaskFeedback> {
  const response = await authorizedUserFetch(`/api/v1/user-tasks/${encodeURIComponent(taskId)}/listing-feedback`, input ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(input) } : undefined);
  if (!response.ok) throw new Error(response.status === 409 ? "任务或推荐已更新，请刷新后再操作。" : response.status === 404 ? "此任务或房源反馈已不可用，请刷新。" : `房源反馈暂不可用（${response.status}）。`);
  return response.json();
}
export const getTaskFeedback = (taskId: string) => request(taskId);
export const applyListingFeedback = (taskId: string, input: FeedbackInput) => request(taskId, input);
