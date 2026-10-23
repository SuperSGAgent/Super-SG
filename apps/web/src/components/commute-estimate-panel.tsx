"use client";

import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { confirmCommuteDestination, estimateAdvisorCommute, getAdvisorRouteBatch, type AdvisorRouteBatch, type CommuteEstimate } from "@/lib/commute-api";
import { disclosedRouteEvidence } from "@/lib/advisor-route-evidence";
import { hasCurrentObservedRoutes, type RecommendationExperience, type SearchSession } from "@/lib/search-api";
import { ExplicitRoutePanel } from "@/components/advisor-route-panel";

/** Server chooses the estimation scenario; a renter never has to fill a route form. */
export function CommuteEstimatePanel({ session, onRecommendation }: { session: SearchSession; onRecommendation: (value: RecommendationExperience) => void }) {
  const observedRoutes = hasCurrentObservedRoutes(session.recommendation);
  const taskId = session.taskId;
  const revision = session.preferenceRevision;
  const feedback = session.recommendation?.binding.feedback_revision ?? 0;
  const context = `${taskId}:${revision}:${feedback}`;
  const [selected, setSelected] = useState<{ context: string; text: string } | null>(null);
  const selectedText = selected?.context === context ? selected.text : undefined;
  const [response, setResponse] = useState<{ context: string; value: CommuteEstimate } | null>(null);
  const [batchState, setBatch] = useState<{ context: string; value: AdvisorRouteBatch } | null>(null);
  const [error, setError] = useState<{ context: string; text: string } | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState(false);
  const [advanced, setAdvanced] = useState(false);
  const callback = useRef(onRecommendation);
  const applied = useRef<string | null>(null);
  const currentContext = useRef(context);
  useEffect(() => { callback.current = onRecommendation; currentContext.current = context; }, [onRecommendation, context]);
  const value = !observedRoutes && response?.context === context ? response.value : null;
  const batch = !observedRoutes && batchState?.context === context ? batchState.value : null;
  useEffect(() => {
    if (!taskId || revision == null || observedRoutes) return;
    let active = true;
    // Persist only an opaque request ID. Remounts do not authorize another paid batch.
    const key = `super-commute-estimate:v2:${context}:${selectedText ?? "primary"}:${attempt}`;
    const id = sessionStorage.getItem(key) ?? crypto.randomUUID();
    sessionStorage.setItem(key, id);
    void estimateAdvisorCommute({ taskId, preferenceRevision: revision, feedbackRevision: feedback, clientRequestId: id, destinationText: selectedText }).then((result) => {
      if (!active) return;
      setResponse({ context, value: result });
      setBatch(result.batch ? { context, value: result.batch } : null);
      setError(null);
    }).catch(() => { if (active) setError({ context, text: "通勤估算暂不可用，仍可查看房源；不会编造时间或放宽你的条件。" }); });
    return () => { active = false; };
  }, [taskId, revision, feedback, context, selectedText, attempt, observedRoutes]);
  const batchId = batch?.id;
  const batchStatus = batch?.status;
  useEffect(() => {
    if (!batchId || !batchStatus || ["completed", "failed", "stale"].includes(batchStatus)) return;
    let active = true;
    let polls = 0;
    const timer = window.setInterval(() => {
      if (++polls > 30) { window.clearInterval(timer); return; }
      void getAdvisorRouteBatch(batchId).then((next) => { if (active) setBatch({ context, value: next }); }).catch(() => { if (active) setError({ context, text: "后台估算仍可能继续，可稍后重新打开查看。" }); });
    }, 2000);
    return () => { active = false; window.clearInterval(timer); };
  }, [batchId, batchStatus, context]);
  useEffect(() => {
    if (batch?.status !== "completed" || !batch.recommendation || batch.preference_revision !== revision || (batch.feedback_revision ?? 0) !== feedback || batch.recommendation.binding.feedback_revision !== feedback || batch.recommendation.binding.context_current === false || applied.current === batch.id) return;
    applied.current = batch.id;
    callback.current(batch.recommendation);
  }, [batch, revision, feedback]);
  if (!taskId || revision == null) return null;
  const confirm = async (index: number) => {
    if (!value?.destination) return;
    setBusy(true);
    try {
      await confirmCommuteDestination(value.destination.id, index, revision);
      if (currentContext.current === context) setAttempt((n) => n + 1);
    } catch { if (currentContext.current === context) setError({ context, text: "地点确认未成功，请补充具体建筑或校区。" }); }
    finally { setBusy(false); }
  };
  return <section aria-label="常去地点与通勤估算" className="min-w-0 space-y-3 rounded-xl border p-4">
    <h3 className="font-semibold">到常去地点，大致多久？</h3>
    <p className="text-sm text-muted-foreground">直接在对话里说，例如“每周三次去 One-North，希望30分钟以内”。不用填写路线表单。</p>
    {observedRoutes && <p role="status" className="text-sm">顾问已取得所选房源的参考路线，时长和出发假设见本轮回复；未查询的其他房源仍待核实。路线不代表当前可租或所有时段均满足。</p>}
    {value && <p role="status" className="break-words text-sm">{value.message}</p>}
    {value?.destination_options.map((text) => <Button key={text} variant="outline" className="h-auto max-w-full whitespace-normal" onClick={() => setSelected({ context, text })}>先比较到 {text}</Button>)}
    {value?.status === "needs_confirmation" && value.destination?.candidates.map((candidate, index) => <Button key={`${candidate.address}:${index}`} variant="outline" disabled={busy} className="h-auto max-w-full whitespace-normal text-left" onClick={() => void confirm(index)}>{candidate.address}</Button>)}
    {batch && <p role="status" className="text-sm">{batch.status === "completed" ? `本轮取得${batch.routes.filter((route) => route.status === "available" && route.total_minutes != null).length}套房源的参考估算；其余没有分钟数的房源仍待核实。` : batch.status === "failed" ? "目前缺少可用路线或精确房源位置，不能可靠给出时间。" : batch.status === "stale" ? "需求或证据已改变，这次旧估算不用于推荐。" : "正在按常去地点估算，不影响你继续看房。"}</p>}
    {disclosedRouteEvidence(batch).map(({ title, route }) => <div key={route.cache_id} className="rounded-lg bg-muted p-3 text-sm">
      <p className="break-words font-medium">{title} · {route.status === "available" && route.total_minutes != null ? `约${Math.max(5, Math.ceil(route.total_minutes / 5) * 5)}分钟` : "暂无法估算"}</p>
      <p className="mt-1 break-words text-xs text-muted-foreground">{route.legs.map((leg) => [leg.mode, leg.route_name, leg.to_name].filter(Boolean).join(" ")).join(" → ")}</p>
      <details className="mt-2 text-xs text-muted-foreground"><summary>查看估算依据</summary><p>来源：{route.provider}；参考出发：{new Date(batch!.query.travel_at).toLocaleString("zh-SG", { timeZone: "Asia/Singapore" })}（新加坡）。已向上取整到5分钟，仅供初步比较；拥堵、等待和具体出发时刻会改变结果。</p></details>
    </div>)}
    {!observedRoutes && error?.context === context && <p role="alert" className="text-sm text-destructive">{error.text}</p>}
    <details onToggle={(event) => setAdvanced(event.currentTarget.open)}><summary className="cursor-pointer text-xs text-muted-foreground">可选：按指定方式和时刻进一步比较</summary>{advanced && <div className="mt-3"><ExplicitRoutePanel session={session} onRecommendation={onRecommendation} /></div>}</details>
  </section>;
}
