"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { confirmCommuteDestination, getAdvisorRouteBatch, getAdvisorRouteStatus, latestAdvisorRouteBatch, listCommuteDestinations, queueAdvisorRoutes, resolveCommuteDestination, type AdvisorRouteBatch, type CommuteDestination } from "@/lib/commute-api";
import { disclosedRouteEvidence } from "@/lib/advisor-route-evidence";
import { singaporeDepartureIso, singaporeInputTime } from "@/lib/commute-time";
import type { RecommendationExperience, SearchSession } from "@/lib/search-api";

const terminal = (batch: AdvisorRouteBatch) => ["completed", "failed", "stale"].includes(batch.status);

export function ExplicitRoutePanel({ session, onRecommendation }: { session: SearchSession; onRecommendation: (value: RecommendationExperience) => void }) {
  const taskId = session.taskId;
  const revision = session.preferenceRevision;
  const feedbackRevision = session.recommendation?.binding.feedback_revision ?? 0;
  const [rawText, setRawText] = useState("");
  const [destination, setDestination] = useState<CommuteDestination | null>(null);
  const [mode, setMode] = useState<"" | "transit" | "walk">("");
  const [travelAt, setTravelAt] = useState("");
  const [maxWalk, setMaxWalk] = useState(1000);
  const [maxTransfers, setMaxTransfers] = useState(2);
  const [available, setAvailable] = useState<boolean | null>(null);
  const [batch, setBatch] = useState<AdvisorRouteBatch | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pollPaused, setPollPaused] = useState(false);
  const onResult = useRef(onRecommendation);
  const applied = useRef<string | null>(null);
  const generation = useRef(0);
  useEffect(() => { onResult.current = onRecommendation; }, [onRecommendation]);
  const accept = useCallback((value: AdvisorRouteBatch) => {
    setBatch(value);
    if (value.status === "completed" && value.recommendation && value.preference_revision === revision && (value.feedback_revision ?? 0) === feedbackRevision && (value.recommendation.binding.feedback_revision ?? 0) === feedbackRevision && applied.current !== value.id) {
      applied.current = value.id;
      onResult.current(value.recommendation);
    }
  }, [revision, feedbackRevision]);
  useEffect(() => {
    if (!taskId) return;
    let active = true;
    void Promise.all([getAdvisorRouteStatus(), listCommuteDestinations(taskId), latestAdvisorRouteBatch(taskId)])
      .then(([status, destinations, latest]) => {
        if (!active) return;
        setAvailable(status.available);
        if (destinations[0]) { setDestination(destinations[0]); setRawText(destinations[0].raw_text); }
        if (latest) {
          setMode(latest.query.mode); setTravelAt(singaporeInputTime(latest.query.travel_at));
          setMaxWalk(latest.query.max_walk_distance_m); setMaxTransfers(latest.query.max_transfers);
          if (latest.preference_revision === revision) accept(latest);
        }
      }).catch(() => { if (active) setError("路线状态暂时无法读取；通勤仍待核实。"); });
    return () => { active = false; };
  }, [accept, taskId, revision]);
  const batchId = batch?.id;
  const batchStatus = batch?.status;
  useEffect(() => {
    if (!batchId || !batchStatus || ["completed", "failed", "stale"].includes(batchStatus)) return;
    let active = true;
    let polls = 0;
    const queryGeneration = generation.current;
    const timer = window.setInterval(() => {
      if (++polls > 30) { window.clearInterval(timer); setPollPaused(true); return; }
      void getAdvisorRouteBatch(batchId).then((value) => { if (active && generation.current === queryGeneration) accept(value); }).catch(() => {
        if (active) setError("后台核实仍可能继续，可稍后刷新状态。");
      });
    }, 2000);
    return () => { active = false; window.clearInterval(timer); };
  }, [batchId, batchStatus, accept]);
  if (!taskId || revision == null) return null;

  const resolve = async () => {
    setBusy(true); setError(null);
    try {
      const value = await resolveCommuteDestination({ taskId, preferenceRevision: revision, kind: "custom", rawText });
      setDestination(value);
    } catch { setError("目的地尚未核实，请补充邮编或建筑物名称；未生成通勤时间。"); }
    finally { setBusy(false); }
  };
  const confirm = async (index: number) => {
    if (!destination) return;
    setBusy(true); setError(null);
    try { setDestination(await confirmCommuteDestination(destination.id, index, revision)); }
    catch { setError("目的地确认失败，请重新查询。"); }
    finally { setBusy(false); }
  };
  const calculate = async () => {
    if (!destination || !mode || !travelAt) return;
    setBusy(true); setError(null); setPollPaused(false); setBatch(null);
    const queryGeneration = ++generation.current;
    try {
      // The field is explicitly Singapore local time, independent of browser timezone.
      let value = await queueAdvisorRoutes({ taskId, preferenceRevision: revision, feedbackRevision, destinationId: destination.id, clientRequestId: crypto.randomUUID(), mode, travelAt: singaporeDepartureIso(travelAt), maxWalkDistanceM: maxWalk, maxTransfers });
      if (generation.current !== queryGeneration) return;
      accept(value);
      // One short foreground budget; then the independent worker/polling continues.
      if (!terminal(value)) { await new Promise((resolve) => window.setTimeout(resolve, 800)); value = await getAdvisorRouteBatch(value.id); if (generation.current === queryGeneration) accept(value); }
    } catch { setError("路线暂不可用，通勤保持待核实；未放宽任何硬条件。"); }
    finally { setBusy(false); }
  };
  return <section aria-label="核实实际通勤" className="min-w-0 space-y-3 rounded-xl border p-4">
    <div><h3 className="font-semibold">核实实际通勤</h3><p className="mt-1 text-xs text-muted-foreground">确认本次查询的目的地、交通方式和出发时刻后，再核实可能适合的房源。结果只适用于所选条件，不代表全市场最优。</p></div>
    {available === false && <p role="status" className="rounded-lg bg-muted p-3 text-sm">路线服务尚未配置，当前通勤待核实。你仍可完善需求、查看房源，不会生成或推算分钟数。</p>}
    <label className="block text-sm">目的地邮编或建筑物<input value={rawText} onChange={(event) => { setRawText(event.target.value); setDestination(null); }} className="mt-1 w-full rounded-lg border px-3 py-2" /></label>
    <Button type="button" variant="outline" onClick={() => void resolve()} disabled={busy || rawText.trim().length < 2}>核实目的地</Button>
    {destination?.ambiguous && <div className="space-y-2 text-sm"><p>请确认具体目的地，不能用区域中心代替：</p>{destination.candidates.map((candidate, index) => <Button type="button" key={`${candidate.address}-${index}`} variant="outline" className="h-auto max-w-full whitespace-normal break-words text-left" onClick={() => void confirm(index)} disabled={busy}>{candidate.address}</Button>)}</div>}
    {destination && !destination.ambiguous && destination.latitude != null && <p className="break-words text-xs text-muted-foreground">已核实目的地：{destination.standardized_address}</p>}
    <div className="grid min-w-0 gap-3 sm:grid-cols-2">
      <label className="text-sm">本次交通方式<select value={mode} onChange={(event) => setMode(event.target.value as typeof mode)} className="mt-1 w-full rounded-lg border px-3 py-2"><option value="">请选择</option><option value="transit">公共交通</option><option value="walk">步行</option></select></label>
      <label className="min-w-0 text-sm">本次出发时刻（新加坡 UTC+8）<input type="datetime-local" step={1} value={travelAt} onChange={(event) => setTravelAt(event.target.value)} className="mt-1 min-w-0 max-w-full w-full rounded-lg border px-3 py-2" /></label>
      <label className="text-sm">最多步行距离<select value={maxWalk} onChange={(event) => setMaxWalk(Number(event.target.value))} className="mt-1 w-full rounded-lg border px-3 py-2"><option value={500}>500 m</option><option value={1000}>1 km</option><option value={2000}>2 km</option></select></label>
      <label className="text-sm">最多换乘次数<select value={maxTransfers} onChange={(event) => setMaxTransfers(Number(event.target.value))} className="mt-1 w-full rounded-lg border px-3 py-2">{[0,1,2,3].map((count) => <option key={count} value={count}>{count} 次</option>)}</select></label>
    </div>
    <p className="text-xs text-muted-foreground">当前仅支持按出发时刻查询，不把到达时刻倒算为出发时间；未选择时不会默认使用任何时刻。</p>
    <div className="flex flex-wrap gap-2"><Button type="button" onClick={() => void calculate()} disabled={busy || available !== true || !mode || !travelAt || !destination || destination.ambiguous || destination.latitude == null}>核实通勤并更新推荐</Button>{batch && <Button type="button" variant="outline" disabled={busy} onClick={() => { void getAdvisorRouteBatch(batch.id).then(accept).catch(() => setError("状态暂不可用。")); }}>刷新核实状态</Button>}</div>
    {batch && <p role="status" className="break-words text-sm">{batch.status === "completed" ? (batch.failed_candidates ? "已按可核实的路线更新推荐，部分通勤仍待确认。" : "路线核实完成，已按当前证据更新推荐。") : batch.status === "stale" ? "需求、查询或房源证据已变化，旧结果未用于当前推荐。" : batch.status === "failed" ? "路线未能核实，原有硬条件保持不变。" : "后台正在核实，当前通勤仍待确认。"}{pollPaused ? " 后台工作未取消，可稍后刷新。" : ""}</p>}
    {batch && <p className="text-xs text-muted-foreground">查询：{new Date(batch.query.travel_at).toLocaleString("zh-SG", { timeZone: "Asia/Singapore" })} · 新加坡 UTC+8 · {batch.query.mode === "transit" ? "公共交通" : "步行"}。路线证据有有效期；查询失败不等于无路线。</p>}
    {disclosedRouteEvidence(batch).map(({ title, route }) => <details key={route.cache_id} className="min-w-0 rounded-lg border p-3 text-xs text-muted-foreground">
      <summary className="cursor-pointer break-words font-medium text-foreground">路线证据 · {title}</summary>
      <p className="mt-2">来源：{route.provider} · {route.provider_version}</p>
      <p>{route.status === "available" ? `${route.total_minutes} 分钟；步行 ${route.walking_seconds == null ? "待核实" : `${(route.walking_seconds / 60).toFixed(1)} 分钟`}；换乘 ${route.transfers == null ? "待核实" : `${route.transfers} 次`}` : "本次所选条件下无可用路线，不代表其他条件无路线。"}</p>
      <p>查询时间：{new Date(route.queried_at).toLocaleString("zh-SG", { timeZone: "Asia/Singapore" })}</p>
      <p>有效至：{new Date(route.expires_at).toLocaleString("zh-SG", { timeZone: "Asia/Singapore" })} · 新加坡 UTC+8</p>
      <ol className="mt-2 space-y-1">{route.legs.map((leg) => <li key={leg.sequence} className="break-words">{leg.sequence}. {leg.mode}{leg.route_name ? ` ${leg.route_name}` : ""} · {(leg.duration_seconds / 60).toFixed(1)} 分钟{leg.from_name && leg.to_name ? ` · ${leg.from_name} → ${leg.to_name}` : ""}</li>)}</ol>
    </details>)}
    {error && <p role="alert" className="break-words text-sm text-destructive">{error}</p>}
  </section>;
}
