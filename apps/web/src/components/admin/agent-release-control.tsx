"use client";

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  activateAgentRelease,
  assignTaskAgentRelease,
  createAgentRelease,
  createBehaviorProfile,
  createPolicyProfile,
  evaluateAgentRelease,
  listAgentEvaluations,
  listAgentReleaseAudit,
  listAgentReleases,
  listBehaviorProfiles,
  listLLMProfiles,
  listPolicyProfiles,
  retireAgentRelease,
  stageAgentRelease,
  type AgentEvaluation,
  type AgentRelease,
  type AgentReleaseAudit,
  type EvaluationMetrics,
  type LLMProfile,
  type VersionedProfile,
} from "@/lib/admin-llm-api";

const PASSING_METRICS: EvaluationMetrics = {
  scenarioCount: 10,
  requirementRetentionRate: 0.98,
  structuredSuccessRate: 0.98,
  toolSuccessRate: 0.95,
  hardViolationRate: 0,
  unsupportedClaimRate: 0,
  p95LatencyMs: 15000,
  estimatedCostMicrousd: 1,
  evaluationBudgetMicrousd: 1,
};

export function AgentReleaseControl() {
  const [models, setModels] = useState<LLMProfile[]>([]);
  const [behaviors, setBehaviors] = useState<VersionedProfile[]>([]);
  const [policies, setPolicies] = useState<VersionedProfile[]>([]);
  const [releases, setReleases] = useState<AgentRelease[]>([]);
  const [evaluations, setEvaluations] = useState<AgentEvaluation[]>([]);
  const [audit, setAudit] = useState<AgentReleaseAudit[]>([]);
  const [name, setName] = useState("Rental agent");
  const [modelId, setModelId] = useState("");
  const [fallbackId, setFallbackId] = useState("");
  const [behaviorId, setBehaviorId] = useState("");
  const [policyId, setPolicyId] = useState("");
  const [behaviorName, setBehaviorName] = useState("Rental behavior");
  const [behaviorInstructions, setBehaviorInstructions] = useState("");
  const [policyStructuredOutput, setPolicyStructuredOutput] = useState<"json_object" | "json_schema_v1">("json_object");
  const [policyCapabilities, setPolicyCapabilities] = useState<Array<"journey" | "secondhand">>([]);
  const [policyName, setPolicyName] = useState("Bounded rental tools");
  const [policyMaxOutputTokens, setPolicyMaxOutputTokens] = useState("800");
  const [transitionReason, setTransitionReason] = useState("");
  const [evaluationReleaseId, setEvaluationReleaseId] = useState("");
  const [datasetVersion, setDatasetVersion] = useState("golden-scenarios-v1");
  const [artifactSha, setArtifactSha] = useState("");
  const [metrics, setMetrics] = useState(PASSING_METRICS);
  const [migrationTaskId, setMigrationTaskId] = useState("");
  const [migrationReleaseId, setMigrationReleaseId] = useState("");
  const [migrationReason, setMigrationReason] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [nextModels, nextBehaviors, nextPolicies, nextReleases, nextEvaluations, nextAudit] = await Promise.all([
      listLLMProfiles(), listBehaviorProfiles(), listPolicyProfiles(), listAgentReleases(), listAgentEvaluations(), listAgentReleaseAudit(),
    ]);
    setModels(nextModels); setBehaviors(nextBehaviors); setPolicies(nextPolicies); setReleases(nextReleases); setEvaluations(nextEvaluations); setAudit(nextAudit);
    setModelId((value) => value || nextModels[0]?.id || "");
    setBehaviorId((value) => value || nextBehaviors[0]?.id || "");
    setPolicyId((value) => value || nextPolicies[0]?.id || "");
    setEvaluationReleaseId((value) => value || nextReleases.find((item) => ["draft", "evaluated"].includes(item.status))?.id || "");
  }, []);
  useEffect(() => { const timer = window.setTimeout(() => void load().catch((cause) => setError(cause instanceof Error ? cause.message : "Release governance could not be loaded.")), 0); return () => window.clearTimeout(timer); }, [load]);

  async function act(operation: () => Promise<unknown>) {
    setPending(true); setError(null);
    try { await operation(); await load(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Release operation failed."); }
    finally { setPending(false); }
  }

  const setMetric = (key: keyof EvaluationMetrics, value: string) => setMetrics((current) => ({ ...current, [key]: Number(value) }));

  return <section className="space-y-5" aria-labelledby="release-heading">
    <div><h2 id="release-heading" className="text-xl font-semibold">Agent Release governance</h2><p className="text-sm text-muted-foreground">Immutable lifecycle: draft → evaluated → staged → active → retired. The server computes qualification; changing the active release affects new tasks only.</p></div>
    {error && <p role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">{error}</p>}
    <div className="grid gap-4 lg:grid-cols-2">
      <Card><CardHeader><CardTitle>Create behavior version</CardTitle></CardHeader><CardContent className="grid gap-3">
        <label className="text-sm">Name<input className="mt-1 w-full rounded border px-3 py-2" value={behaviorName} onChange={(event) => setBehaviorName(event.target.value)} /></label>
        <label className="text-sm">Additional instructions<textarea className="mt-1 min-h-24 w-full rounded border px-3 py-2" value={behaviorInstructions} onChange={(event) => setBehaviorInstructions(event.target.value)} placeholder="Optional, versioned instructions" /></label>
        <Button disabled={pending || !behaviorName.trim()} onClick={() => void act(() => createBehaviorProfile(behaviorName.trim(), behaviorInstructions.trim()))}>Create behavior version</Button>
      </CardContent></Card>
      <Card><CardHeader><CardTitle>Create policy version</CardTitle></CardHeader><CardContent className="grid gap-3">
        <label className="text-sm">Name<input className="mt-1 w-full rounded border px-3 py-2" value={policyName} onChange={(event) => setPolicyName(event.target.value)} /></label>
        <label className="text-sm">Maximum output tokens<input type="number" min="1" max="32000" className="mt-1 w-full rounded border px-3 py-2" value={policyMaxOutputTokens} onChange={(event) => setPolicyMaxOutputTokens(event.target.value)} /></label>
        <label className="block text-sm">新增业务动作格式（需先验证模型支持）<select value={policyStructuredOutput} onChange={(event) => setPolicyStructuredOutput(event.target.value as "json_object" | "json_schema_v1")} className="mt-1 w-full rounded border px-3 py-2"><option value="json_object">JSON对象</option><option value="json_schema_v1">严格结构化输出</option></select></label>
        <fieldset className="space-y-2 text-sm"><legend>额外业务能力（默认关闭；不改变模型凭据授权）</legend>{([['journey', '独立出行'], ['secondhand', '私有二手商品查询']] as const).map(([id, label]) => <label key={id} className="flex items-center gap-2"><input type="checkbox" checked={policyCapabilities.includes(id)} onChange={(event) => setPolicyCapabilities((values) => event.target.checked ? [...values, id] : values.filter((value) => value !== id))} />{label}</label>)}</fieldset>
        <Button disabled={pending || !policyName.trim() || Number(policyMaxOutputTokens) < 1} onClick={() => void act(() => createPolicyProfile(policyName.trim(), { maxOutputTokens: Number(policyMaxOutputTokens), capabilities: policyCapabilities, structuredOutput: policyStructuredOutput }))}>Create policy version</Button>
      </CardContent></Card>
    </div>

    <Card><CardHeader><CardTitle>Create immutable draft</CardTitle></CardHeader><CardContent className="grid gap-3 sm:grid-cols-2">
      <label className="text-sm">Release name<input className="mt-1 w-full rounded border px-3 py-2" value={name} onChange={(event) => setName(event.target.value)} /></label>
      <label className="text-sm">Primary model<select className="mt-1 w-full rounded border px-3 py-2" value={modelId} onChange={(event) => setModelId(event.target.value)}><option value="">Select</option>{models.filter((item) => item.enabled).map((item) => <option key={item.id} value={item.id}>{item.name} · {item.model}</option>)}</select></label>
      <label className="text-sm">Fallback model<select className="mt-1 w-full rounded border px-3 py-2" value={fallbackId} onChange={(event) => setFallbackId(event.target.value)}><option value="">None</option>{models.filter((item) => item.enabled && item.id !== modelId).map((item) => <option key={item.id} value={item.id}>{item.name} · {item.model}</option>)}</select></label>
      <label className="text-sm">Behavior version<select className="mt-1 w-full rounded border px-3 py-2" value={behaviorId} onChange={(event) => setBehaviorId(event.target.value)}><option value="">Select</option>{behaviors.map((item) => <option key={item.id} value={item.id}>{item.name} v{item.version}</option>)}</select></label>
      <label className="text-sm">Policy version<select className="mt-1 w-full rounded border px-3 py-2" value={policyId} onChange={(event) => setPolicyId(event.target.value)}><option value="">Select</option>{policies.map((item) => <option key={item.id} value={item.id}>{item.name} v{item.version}</option>)}</select></label>
      <div className="flex items-end justify-end"><Button disabled={pending || !name.trim() || !modelId || !behaviorId || !policyId} onClick={() => void act(() => createAgentRelease({ name: name.trim(), modelProfileId: modelId, fallbackModelProfileId: fallbackId || null, behaviorProfileId: behaviorId, policyProfileId: policyId }))}>Create draft</Button></div>
    </CardContent></Card>

    <Card><CardHeader><CardTitle>Persist evaluation evidence</CardTitle></CardHeader><CardContent className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      <label className="text-sm">Draft release<select className="mt-1 w-full rounded border px-3 py-2" value={evaluationReleaseId} onChange={(event) => setEvaluationReleaseId(event.target.value)}><option value="">Select</option>{releases.filter((item) => ["draft", "evaluated"].includes(item.status)).map((item) => <option key={item.id} value={item.id}>{item.name} v{item.version} · {item.status}</option>)}</select></label>
      <label className="text-sm">Dataset version<input className="mt-1 w-full rounded border px-3 py-2" value={datasetVersion} onChange={(event) => setDatasetVersion(event.target.value)} /></label>
      <label className="text-sm">Artifact SHA-256<input className="mt-1 w-full rounded border px-3 py-2 font-mono text-xs" value={artifactSha} onChange={(event) => setArtifactSha(event.target.value)} /></label>
      {Object.entries(metrics).map(([key, value]) => <label key={key} className="text-sm">{key}<input type="number" step={key.includes("Rate") ? "0.01" : "1"} className="mt-1 w-full rounded border px-3 py-2" value={value} onChange={(event) => setMetric(key as keyof EvaluationMetrics, event.target.value)} /></label>)}
      <div className="flex items-end justify-end"><Button disabled={pending || !evaluationReleaseId || artifactSha.length !== 64 || !datasetVersion.trim()} onClick={() => void act(() => evaluateAgentRelease(evaluationReleaseId, { datasetVersion, artifactSha256: artifactSha, metrics }))}>Run server gate</Button></div>
      <p className="text-xs text-muted-foreground sm:col-span-2 lg:col-span-3">A client cannot set qualified directly. The server applies versioned thresholds and persists both passed and failed runs.</p>
    </CardContent></Card>

    <label className="block text-sm font-medium">Lifecycle / rollback reason<input className="mt-1 w-full rounded border px-3 py-2 font-normal" value={transitionReason} onChange={(event) => setTransitionReason(event.target.value)} placeholder="Required for stage, activation, rollback or retirement" /></label>
    <div className="grid min-w-0 gap-3 md:grid-cols-2">{releases.map((release) => <Card key={release.id} className="min-w-0 overflow-hidden"><CardHeader><CardTitle className="flex flex-wrap justify-between gap-2"><span>{release.name} v{release.version}</span><span className="text-xs">{release.isDefault ? "ACTIVE DEFAULT" : release.status.toUpperCase()}</span></CardTitle></CardHeader><CardContent className="space-y-2 text-sm"><p>{release.providerType} · {release.model}</p><p>Behavior: {release.behaviorProfile.name} v{release.behaviorProfile.version}</p><p>Policy: {release.policyProfile.name} v{release.policyProfile.version}</p><p>Fallback: {release.fallbackModel ?? "none"}</p><div className="flex flex-wrap gap-2">{release.status === "evaluated" && <Button disabled={pending || transitionReason.trim().length < 8} onClick={() => void act(() => stageAgentRelease(release.id, transitionReason.trim()))}>Stage</Button>}{release.status === "staged" && release.activatedAt && <Button disabled={pending || transitionReason.trim().length < 8} onClick={() => void act(() => activateAgentRelease(release.id, transitionReason.trim()))}>Emergency rollback</Button>}{release.status === "staged" && !release.activatedAt && <span className="rounded border px-2 py-1 text-xs text-muted-foreground">Start shadow rollout in Governance</span>}{!release.isDefault && release.status !== "retired" && <Button variant="outline" disabled={pending || transitionReason.trim().length < 8} onClick={() => void act(() => retireAgentRelease(release.id, transitionReason.trim()))}>Retire</Button>}</div></CardContent></Card>)}</div>

    {releases.some((item) => item.status === "active") && <Card><CardHeader><CardTitle>Explicit task migration</CardTitle></CardHeader><CardContent className="grid gap-3 sm:grid-cols-2"><label className="text-sm">Task ID<input className="mt-1 w-full rounded border px-3 py-2" value={migrationTaskId} onChange={(event) => setMigrationTaskId(event.target.value)} /></label><label className="text-sm">Active release<select className="mt-1 w-full rounded border px-3 py-2" value={migrationReleaseId} onChange={(event) => setMigrationReleaseId(event.target.value)}><option value="">Select</option>{releases.filter((item) => item.status === "active").map((item) => <option key={item.id} value={item.id}>{item.name} v{item.version}</option>)}</select></label><label className="text-sm sm:col-span-2">Reason<input className="mt-1 w-full rounded border px-3 py-2" value={migrationReason} onChange={(event) => setMigrationReason(event.target.value)} /></label><div className="sm:col-span-2 flex justify-end"><Button disabled={pending || !migrationReleaseId || !migrationTaskId || migrationReason.trim().length < 8} onClick={() => void act(() => assignTaskAgentRelease(migrationReleaseId, migrationTaskId, migrationReason.trim()))}>Migrate next turn</Button></div></CardContent></Card>}

    <div className="grid gap-4 lg:grid-cols-2"><Card><CardHeader><CardTitle>Evaluation history</CardTitle></CardHeader><CardContent className="space-y-3">{evaluations.slice(0, 10).map((item) => <div key={item.id} className="min-w-0 rounded border p-3 text-sm"><div className="flex flex-wrap justify-between gap-2"><strong>{item.status.toUpperCase()}</strong><span>{item.thresholdVersion}</span></div><p className="mt-1 break-all font-mono text-xs">{item.artifactSha256}</p><p className="mt-1">{item.datasetVersion} · failures: {item.failures.join(", ") || "none"}</p></div>)}{!evaluations.length && <p className="text-sm text-muted-foreground">No evaluations yet.</p>}</CardContent></Card><Card><CardHeader><CardTitle>Release audit</CardTitle></CardHeader><CardContent className="space-y-3">{audit.slice(0, 10).map((item) => <div key={item.id} className="rounded border p-3 text-sm"><div className="flex flex-wrap justify-between gap-2"><strong>{item.action.replaceAll("_", " ")}</strong><span className="text-xs">{new Date(item.createdAt).toLocaleString()}</span></div><p className="mt-1 break-words">{item.reason}</p><p className="mt-1 break-all font-mono text-xs text-muted-foreground">{item.releaseId} · {item.actor}</p></div>)}{!audit.length && <p className="text-sm text-muted-foreground">No release activity yet.</p>}</CardContent></Card></div>
  </section>;
}
