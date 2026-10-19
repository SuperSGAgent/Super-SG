import { authorizedUserFetch } from "@/lib/auth-client";

export type OwnerListingDraft = {
  title: string | null; address: string | null; rental_mode: "whole_unit" | "shared" | null;
  property_type: "condominium" | "apartment" | "hdb_block" | "landed" | "other" | null;
  monthly_rent_sgd: number | string | null; bedrooms: number | null; bathrooms: number | string | null;
  max_occupants?: number | null;
  area_sqft: number | string | null; available_from: string | null;
  furnishing: "furnished" | "partially_furnished" | "unfurnished" | null;
  lease_term: string | null; description: string | null;
  landlord_resident?: boolean | null;
  two_occupants_allowed?: boolean | null;
  two_occupant_rent_sgd?: number | string | null;
  utilities_included?: boolean | null;
  cooking_allowed?: boolean | null;
  private_bathroom?: boolean | null;
};

// Client-side feedback only; the server's typed validators remain authoritative.
export function ownerDraftValidationMessage(draft: OwnerListingDraft | null): string | null {
  const price = draft?.two_occupant_rent_sgd;
  if (draft?.two_occupants_allowed === false && price != null) return "已标记不接受两人入住，请清除两人价格或更正入住政策。";
  if (price != null && (!Number.isFinite(Number(price)) || Number(price) <= 0)) return "两人入住月租必须是大于 0 的金额。";
  if (draft?.max_occupants != null && (!Number.isInteger(draft.max_occupants) || draft.max_occupants < 1 || draft.max_occupants > 99)) return "最多入住人数须为 1 到 99 之间的整数。";
  return null;
}

export type OwnerFieldIssue = { field: string; code: string; message: string };
export type OwnerPublishResult = {
  listing_id: string; submission_id: string; media_count: number;
  status: "active" | "unavailable" | null;
  publication_status: "draft" | "published" | "archived";
  outcome: "created" | "duplicate"; replayed: boolean;
};

const ownerFieldLabels: Record<string, string> = {
  title: "标题", address: "地址", rental_mode: "整租或合租模式", property_type: "房产类型",
  monthly_rent_sgd: "正数 SGD 月租", bedrooms: "卧室数", bathrooms: "卫浴数", area_sqft: "面积",
  max_occupants: "最多入住人数",
  available_from: "入住日期", furnishing: "家具", lease_term: "租期", description: "描述",
  landlord_resident: "房东是否同住", two_occupants_allowed: "是否接受两人入住",
  two_occupant_rent_sgd: "两人入住月租", utilities_included: "租金是否包含水电网",
  cooking_allowed: "是否允许做饭", private_bathroom: "是否独享浴室",
  media_ids: "上传图片", upload_session_id: "上传会话",
};

async function ownerPublicationError(response: Response): Promise<Error> {
  const payload = await response.json().catch(() => null);
  const code = payload?.detail?.code;
  const messages: Record<string, string> = {
    "OWNER_INTAKE.IDEMPOTENCY_CONFLICT": "这次发布已提交，内容随后发生了变化。请查看原结果，或点击“新任务”重新发布。",
    "OWNER_INTAKE.MEDIA_INVALID": "图片不属于当前上传会话或已被使用，请检查上传内容。",
    "MEDIA.IMAGE_REQUIRED": "请至少上传一张自己的房源图片。",
    "INTAKE.SOURCE_NOT_CONFIGURED": "发布服务暂未配置完成，请稍后重试。",
    "OWNER_INTAKE.PERSISTENCE_UNAVAILABLE": "发布服务暂时不可用，请保留当前任务并重试。相同请求不会重复创建房源。",
    "OWNER_INTAKE.RESULT_UNAVAILABLE": "原发布结果暂时不可用，请稍后重试。",
  };
  if (typeof code === "string" && messages[code]) return new Error(messages[code]);
  if (response.status === 422) {
    const fields: string[] = [];
    for (const issue of payload?.detail?.field_issues ?? []) {
      fields.push(ownerFieldLabels[issue.field] ?? "房源信息");
    }
    for (const issue of payload?.error?.details ?? []) {
      const field = issue.location?.find((part: unknown) => typeof part === "string" && part in ownerFieldLabels);
      fields.push(ownerFieldLabels[field] ?? "房源信息");
    }
    return new Error(`请检查${[...new Set(fields)].join("、") || "房源信息"}，更正后再发布。`);
  }
  if (response.status === 401 || response.status === 403) return new Error("请登录有发布权限的账户后重试。");
  return new Error(`发布失败（${response.status}），请保留当前任务并重试。`);
}

export function describeOwnerPublication(result: OwnerPublishResult): string {
  if (result.replayed) {
    const original = result.outcome === "duplicate" ? "这次投稿之前已确认重复" : "这次发布之前已成功";
    return `${original}，已恢复原结果：${result.listing_id}（未重复创建；不代表当前仍在上架）`;
  }
  if (result.outcome === "duplicate") {
    const archived = result.publication_status !== "published" || result.status !== "active";
    return `已存在相同房源，未重复发布：${result.listing_id}${archived ? "（原房源当前未上架，本次未重新上架）" : ""}`;
  }
  return `房源已写入数据库：${result.listing_id}（${result.media_count} 个媒体文件）`;
}

export async function routeSuperIntent(message: string, taskId?: string | null) {
  const response = await authorizedUserFetch("/api/v1/super-intent", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ message, task_id: taskId ?? null }) });
  if (!response.ok) throw new Error(`Super unavailable (${response.status}).`);
  return response.json() as Promise<{ intent: "find_home" | "list_property" | "unclear"; reply: string; model: string }>;
}

export async function transcribeSpeech(audio: Blob) {
  const response = await authorizedUserFetch("/api/v1/speech/transcriptions", {
    method: "POST",
    headers: { "Content-Type": audio.type || "audio/webm" },
    body: audio,
  });
  if (!response.ok) throw new Error(`语音识别失败 (${response.status})。`);
  return response.json() as Promise<{ text: string; model: string }>;
}

export async function ownerChat(messages: Array<{ role: "user" | "assistant"; content: string }>, taskId?: string | null, currentDraft?: OwnerListingDraft | null) {
  const response = await authorizedUserFetch("/api/v1/owner-chat", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ messages, task_id: taskId ?? null, current_draft: currentDraft ?? null }) });
  if (!response.ok) throw new Error(`Owner assistant unavailable (${response.status}).`);
  return response.json() as Promise<{ reply: string; model: string; ready: boolean; listing: OwnerListingDraft | null; field_issues: OwnerFieldIssue[] }>;
}

export type MediaAnalysis = {
  analysis: string | null;
  // Optional only for restored tasks created before analysis status was retained.
  analysis_status?: "completed" | "skipped_too_large" | "unavailable" | "failed";
  analysis_error_code?: "not_configured" | "model_unavailable" | "authentication_failed" | "rate_limited" | "timeout" | "provider_unavailable" | "invalid_response" | null;
};

export function describeMediaAnalysis(media: MediaAnalysis): string {
  if ((!media.analysis_status || media.analysis_status === "completed") && media.analysis?.trim()) return "视觉分析完成";
  if (!media.analysis_status) return "未记录视觉分析结果";
  if (media.analysis_status === "skipped_too_large") return "文件已保存；文件超过视觉分析大小限制，未进行分析。可继续手动填写房源。";
  if (media.analysis_status === "unavailable") return "文件已保存；视觉分析暂不可用。可继续手动填写房源。";
  const reasons = {
    not_configured: "视觉分析暂不可用",
    model_unavailable: "视觉模型暂不可用",
    authentication_failed: "视觉服务授权失败",
    rate_limited: "视觉服务繁忙",
    timeout: "视觉分析超时",
    provider_unavailable: "视觉服务连接失败",
    invalid_response: "视觉服务未返回有效描述",
  };
  const reason = media.analysis_error_code && Object.hasOwn(reasons, media.analysis_error_code)
    ? reasons[media.analysis_error_code] : "视觉分析失败";
  return `文件已保存；${reason}。可继续手动填写房源。`;
}

export async function uploadListingMedia(file: File, uploadSessionId: string) {
  const response = await authorizedUserFetch("/api/v1/listing-media", { method: "POST", headers: { "Content-Type": file.type, "X-Upload-Session-Id": uploadSessionId, "X-Filename": encodeURIComponent(file.name) }, body: file });
  if (!response.ok) throw new Error(`Media upload failed (${response.status}).`);
  return response.json() as Promise<MediaAnalysis & { id: string; media_type: "image" | "video"; url: null }>;
}

export async function publishOwnerListing(uploadSessionId: string, mediaIds: string[], listing: OwnerListingDraft) {
  const response = await authorizedUserFetch("/api/v1/owner-listings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ upload_session_id: uploadSessionId, media_ids: mediaIds, listing }) });
  if (!response.ok) throw await ownerPublicationError(response);
  return response.json() as Promise<OwnerPublishResult>;
}
