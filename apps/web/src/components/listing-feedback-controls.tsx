"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { applyListingFeedback, getTaskFeedback, type TaskFeedback } from "@/lib/listing-feedback-api";
import type { RecommendationExperience } from "@/lib/search-api";
import type { UserTask } from "@/lib/user-task-api";

type Callbacks = { onChanged: (taskId: string, feedbackRevision?: number) => Promise<void>; onBusy: (busy: boolean) => void };

export function RejectListingButton({ task, recommendation, listingId, disabled, onChanged, onBusy }: Callbacks & { task: UserTask; recommendation: RecommendationExperience; listingId: string; disabled: boolean }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const current = recommendation.binding.preference_revision === task.preferenceRevision && (recommendation.binding.feedback_revision ?? 0) === task.feedbackRevision;
  async function react(action: "reject" | "like") {
    setBusy(true); onBusy(true); setError(null);
    try {
      const result = await applyListingFeedback(task.id, { client_request_id: crypto.randomUUID(), action, listing_id: listingId, source_snapshot_id: recommendation.binding.snapshot_id, expected_preference_revision: task.preferenceRevision, expected_feedback_revision: task.feedbackRevision, ...(action === "reject" && reason.trim() ? { reason: reason.trim() } : {}) });
      await onChanged(task.id, result.feedback_revision);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "排除失败，请重试。"); }
    finally { setBusy(false); onBusy(false); }
  }
  return <div className="space-y-2">
    <Button type="button" variant="outline" size="sm" disabled={disabled || busy || !current} onClick={() => void react("like")}>喜欢这套，保留比较</Button>
    {!open ? <Button type="button" variant="outline" size="sm" disabled={disabled || !current} onClick={() => setOpen(true)}>不考虑这套</Button> : <div className="space-y-2 rounded-lg border p-3">
      <p className="text-sm">只从本任务排除此房，不推断你排斥整个地区或房型。</p>
      <label className="block text-xs">愿意说说原因吗？（选填）<input className="mt-1 w-full min-w-0 rounded border p-2" aria-label="排除此房的原因（选填）" maxLength={280} value={reason} onChange={(event) => setReason(event.target.value)} /></label>
      <div className="flex flex-wrap gap-2"><Button type="button" size="sm" variant="outline" disabled={disabled || busy || !current} onClick={() => void react("reject")}>确认排除此房</Button><Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => setOpen(false)}>取消</Button></div>
    </div>}
    {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
  </div>;
}

export function TaskFeedbackPanel({ task, ...callbacks }: Callbacks & { task: UserTask | null }) {
  const auth = useAuth();
  if (!task || auth.loading) return null;
  return <FeedbackPanel key={`${auth.session?.user.id}:${task.id}:${task.feedbackRevision}`} task={task} {...callbacks} />;
}
function FeedbackPanel({ task, onChanged, onBusy }: Callbacks & { task: UserTask }) {
  const [view, setView] = useState<TaskFeedback | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [reasons, setReasons] = useState<Record<string, string>>({});
  useEffect(() => {
    let active = true;
    void getTaskFeedback(task.id).then((value) => {
      if (!active) return;
      setView(value);
      if (value.feedback_revision !== task.feedbackRevision) void onChanged(task.id, value.feedback_revision).catch((cause: Error) => { if (active) setError(cause.message); });
    }).catch((cause: Error) => { if (active) setError(cause.message); });
    return () => { active = false; };
  }, [task.id, task.feedbackRevision, onChanged]);
  async function update(listingId: string, action: "restore" | "explain" | "unlike") {
    if (!view) return;
    setBusy(true); onBusy(true); setError(null);
    try {
      const next = await applyListingFeedback(task.id, { client_request_id: crypto.randomUUID(), listing_id: listingId, action, expected_preference_revision: view.preference_revision, expected_feedback_revision: view.feedback_revision, ...(action === "explain" ? { reason: reasons[listingId]?.trim() } : {}) });
      setView(next); await onChanged(task.id, next.feedback_revision);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "操作失败。"); }
    finally { setBusy(false); onBusy(false); }
  }
  return <details className="mb-5 rounded-xl border bg-card p-3"><summary className="cursor-pointer text-sm font-medium">本任务房源反馈 · 喜欢 {view?.liked?.length ?? 0} 套 · 已排除 {view?.rejected.length ?? 0} 套</summary><div className="mt-3 space-y-3 text-sm">
    <p>排除仅影响本任务；可以撤销。原因不会自动改动已确认需求或长期记忆，只有你明确提出新要求时才按正常对话确认。</p>
    {error && <p role="alert">{error}</p>}
    <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => { void onChanged(task.id).then(() => getTaskFeedback(task.id)).then(setView).catch((cause: Error) => setError(cause.message)); }}>刷新任务与反馈</Button>
    {view?.liked?.map((item) => <div key={item.listing_id} className="space-y-2 rounded-lg border p-3">
      <p className="break-words font-medium">喜欢 · {item.source_title}</p>
      <p className="text-xs text-muted-foreground">保留比较兴趣，实际条件仍需核实。{item.reason ? `喜欢的原因：${item.reason}` : "可以补充你喜欢的具体方面，帮助后续比较。"}</p>
      <label className="block text-xs">喜欢的原因<input aria-label={`喜欢的原因：${item.source_title}`} maxLength={280} className="mt-1 w-full rounded border p-2" value={reasons[item.listing_id] ?? ""} onChange={(event) => setReasons((previous) => ({ ...previous, [item.listing_id]: event.target.value }))} /></label>
      <Button type="button" size="sm" variant="ghost" disabled={busy || !reasons[item.listing_id]?.trim()} onClick={() => void update(item.listing_id, "explain")}>保存原因</Button>
      <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void update(item.listing_id, "unlike")}>撤销喜欢</Button>
    </div>)}
    {view?.rejected.map((item) => <div key={item.listing_id} className="min-w-0 space-y-2 rounded-lg border p-3">
      <p className="break-words font-medium">{item.source_title}</p><p className="break-words text-xs text-muted-foreground">排除时的房源记录，不代表当前可租。{item.reason ? `你的原因：${item.reason}` : "你还没有说明原因；不会据此推断其他偏好。"}</p>
      <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void update(item.listing_id, "restore")}>撤销排除</Button>
      <label className="block text-xs">补充原因（选填）<input aria-label={`补充排除原因：${item.source_title}`} maxLength={280} className="mt-1 w-full min-w-0 rounded border p-2" value={reasons[item.listing_id] ?? ""} onChange={(event) => setReasons((previous) => ({ ...previous, [item.listing_id]: event.target.value }))} /></label>
      <Button type="button" size="sm" variant="ghost" disabled={busy || !reasons[item.listing_id]?.trim()} onClick={() => void update(item.listing_id, "explain")}>保存本任务反馈原因</Button>
    </div>)}
  </div></details>;
}
