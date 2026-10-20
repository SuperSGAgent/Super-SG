"use client";

import { useEffect, useRef, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { forgetPreferences, getRenterMemory, rememberPreferences, type MemoryPreference, type MemoryView } from "@/lib/renter-memory-api";
import type { UserTask } from "@/lib/user-task-api";

const labels: Record<string, string> = { "rental.privacy": "房间隐私", "cooking.required": "做饭要求", "private_bathroom.required": "独卫要求", "landlord_resident.accepted": "接受屋主同住", furnishing: "家具", "property.type": "住宅类型", "policy.pets": "宠物政策", "policy.visitors": "访客政策" };
function describe(p: MemoryPreference) {
  const value = typeof p.value === "boolean" ? p.value ? "是" : "否" : Array.isArray(p.value) ? p.value.join("、") : String(p.value);
  return `${labels[p.field] ?? p.field}：${value} · ${p.strength === "hard" ? "必须满足" : "偏好"}`;
}

export function RenterMemoryPanel({ task }: { task: UserTask | null }) {
  const auth = useAuth();
  return <MemoryPanel key={`${auth.session?.user.id ?? "none"}:${auth.loading}:${task?.id ?? "new"}:${task?.preferenceRevision ?? 0}`} task={task} />;
}

function MemoryPanel({ task }: { task: UserTask | null }) {
  const auth = useAuth();
  const owner = auth.session?.user.id;
  const [view, setView] = useState<MemoryView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const epoch = useRef(0);
  const context = `${owner ?? ""}:${task?.id ?? ""}:${task?.preferenceRevision ?? 0}`;

  useEffect(() => {
    const generation = ++epoch.current;
    if (auth.loading || auth.isGuest) return;
    void getRenterMemory(task?.id).then((value) => { if (generation === epoch.current) { setView(value); setError(null); } }).catch((cause: Error) => { if (generation === epoch.current) setError(cause.message); });
    return () => { epoch.current = generation + 1; };
  }, [context, auth.loading, auth.isGuest, task?.id]);

  async function perform(action: "refresh" | "remember" | "forget", field?: string) {
    const generation = epoch.current;
    setBusy(true); setError(null);
    try {
      if (action === "remember" && view && task && field) await rememberPreferences(task.id, view, [field]);
      if (action === "forget" && view) await forgetPreferences(view, field ? [field] : view.entries.map((entry) => entry.preference.field));
      const next = await getRenterMemory(task?.id);
      if (generation === epoch.current) setView(next);
    } catch (cause) { if (generation === epoch.current) setError(cause instanceof Error ? cause.message : "操作失败，请刷新。"); }
    finally { if (generation === epoch.current) setBusy(false); }
  }

  if (auth.loading) return null;
  if (auth.isGuest) return <p className="text-xs text-muted-foreground">游客需求仅用于当前任务；登录后可选择记住长期偏好。</p>;
  const seeded = (task?.preferenceState.values as Array<{ source?: string }> | undefined)?.some((value) => value.source === "confirmed_memory");
  return <div className="space-y-2">
    {seeded && <p role="status" className="rounded-lg bg-muted p-3 text-sm">本任务已复用你保存的偏好，可在对话中修改。预算、入住日期和通勤目的地仍需本次确认。</p>}
    <details className="rounded-xl border bg-card p-3"><summary className="cursor-pointer text-sm font-medium">长期偏好 · {view ? `已记住 ${view.entries.length} 项` : "查看与管理"}</summary>
    <Card className="mt-3 min-w-0 border-0 shadow-none" aria-label="长期偏好"><CardHeader><CardTitle className="text-base">你掌控的长期偏好</CardTitle></CardHeader><CardContent className="space-y-3 text-sm">
    <p>只有点击“记住”才保存到此账户，自动用于新的找房任务。预算、入住日期、人数和通勤目的地等需每次确认；推测不会存成事实。</p>
    {seeded && <p>修改本任务不会自动改变长期记忆。</p>}
    <p className="text-xs text-muted-foreground">忘记后不再用于新任务；已有任务及历史对话不会随之删除。要修改长期偏好，请先在对话中明确新要求，再点“记住”。</p>
    {error && <p role="alert">{error}</p>}
    <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void perform("refresh")}>刷新长期偏好</Button>
    {view && <>
      <p className="font-medium">已记住 {view.entries.length} 项</p>
      {view.entries.map(({ preference }) => <div key={preference.field} className="flex flex-wrap items-center gap-2"><span className="min-w-0 break-words">{describe(preference)}</span><Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => void perform("forget", preference.field)}>忘记{labels[preference.field]}</Button></div>)}
      {view.entries.length > 0 && <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void perform("forget")}>忘记全部长期偏好</Button>}
      {view.eligible.length > 0 && <p className="font-medium">本任务中可选择记住的已确认要求</p>}
      {view.eligible.map((preference) => <div key={preference.field} className="flex flex-wrap items-center gap-2"><span className="min-w-0 break-words">{describe(preference)}</span><Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void perform("remember", preference.field)}>记住{labels[preference.field]}</Button></div>)}
      {task && view.eligible.length === 0 && <p className="text-xs text-muted-foreground">尚无可新保存的稳定要求。先在对话中明确偏好；待澄清、临时条件和历史导入不会自动变成长期记忆。</p>}
    </>}
  </CardContent></Card></details></div>;
}
