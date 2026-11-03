import { authorizedUserFetch } from "@/lib/auth-client";

export type RentalConversationAccess = {
  available: boolean;
  code: string | null;
  sign_in_required: boolean;
};

export async function getRentalConversationAccess(taskId?: string): Promise<RentalConversationAccess> {
  const response = await authorizedUserFetch(`/api/v1/rental-chat/access${taskId ? `?task_id=${encodeURIComponent(taskId)}` : ""}`, { cache: "no-store" });
  if (!response.ok) throw new Error("暂时无法确认租房顾问是否可用，请稍后重试。你的输入未提交。");
  return response.json();
}

export function rentalAccessMessage(access: RentalConversationAccess): string {
  if (access.available) return "";
  if (access.sign_in_required) return "当前游客身份无法使用租房顾问，请先登录已获授权的账号。仍可浏览房源；你的输入未提交。";
  if (access.code === "LLM.RATE_LIMITED") return "租房顾问当前额度暂不可用，请稍后重试。你的输入未提交。";
  return "当前账号的租房顾问暂不可用，请联系管理员检查模型配置或授权。你的输入未提交。";
}
