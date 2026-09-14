"use client";

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { activateAgentRelease, assignTaskAgentRelease, createAgentRelease, createBehaviorProfile, createPolicyProfile, listAgentReleaseAudit, listAgentReleases, listBehaviorProfiles, listLLMProfiles, listPolicyProfiles, type AgentRelease, type AgentReleaseAudit, type LLMProfile, type VersionedProfile } from "@/lib/admin-llm-api";

export function AgentReleaseControl() {
  const [models, setModels] = useState<LLMProfile[]>([]);
  const [behaviors, setBehaviors] = useState<VersionedProfile[]>([]);
  const [policies, setPolicies] = useState<VersionedProfile[]>([]);
  const [releases, setReleases] = useState<AgentRelease[]>([]);
  const [audit, setAudit] = useState<AgentReleaseAudit[]>([]);
  const [name, setName] = useState("Rental agent");
  const [modelId, setModelId] = useState("");
  const [fallbackId, setFallbackId] = useState("");
  const [behaviorId, setBehaviorId] = useState("");
  const [policyId, setPolicyId] = useState("");
  const [evidence, setEvidence] = useState("");
  const [migrationTaskId, setMigrationTaskId] = useState("");
  const [migrationReleaseId, setMigrationReleaseId] = useState("");
  const [migrationReason, setMigrationReason] = useState("");
  const [behaviorName, setBehaviorName] = useState("Super concierge behavior");
  const [behaviorGuidance, setBehaviorGuidance] = useState("");
  const [policyName, setPolicyName] = useState("Bounded rental policy");
  const [policyTokens, setPolicyTokens] = useState(800);
  const [policyEgress, setPolicyEgress] = useState<"configured_endpoint" | "local_only">("configured_endpoint");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [nextModels, nextBehaviors, nextPolicies, nextReleases, nextAudit] = await Promise.all([listLLMProfiles(), listBehaviorProfiles(), listPolicyProfiles(), listAgentReleases(), listAgentReleaseAudit()]);
    setModels(nextModels); setBehaviors(nextBehaviors); setPolicies(nextPolicies); setReleases(nextReleases);
    setAudit(nextAudit);
    setModelId((current) => current || nextModels[0]?.id || "");
    setBehaviorId((current) => current || nextBehaviors[0]?.id || "");
    setPolicyId((current) => current || nextPolicies[0]?.id || "");
  }, []);
  useEffect(() => {
    const timer = window.setTimeout(() => void load().catch((cause) => setError(cause instanceof Error ? cause.message : "Release configuration could not be loaded.")), 0);
    return () => window.clearTimeout(timer);
  }, [load]);

  async function createDefaults() {
    setPending(true); setError(null);
    try {
      if (!behaviors.length) await createBehaviorProfile("Super concierge default");
      if (!policies.length) await createPolicyProfile("Bounded rental tools");
      await load();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Defaults could not be created."); }
    finally { setPending(false); }
  }
  async function createBehaviorVersion() {
    setPending(true); setError(null);
    try { await createBehaviorProfile(behaviorName.trim(), behaviorGuidance.trim()); setBehaviorGuidance(""); await load(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Behavior version could not be created."); }
    finally { setPending(false); }
  }
  async function createPolicyVersion() {
    setPending(true); setError(null);
    try { await createPolicyProfile(policyName.trim(), { maxOutputTokens: policyTokens, dataEgressPolicy: policyEgress }); await load(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Policy version could not be created."); }
    finally { setPending(false); }
  }
  async function publish() {
    setPending(true); setError(null);
    try { await createAgentRelease({ name, modelProfileId: modelId, fallbackModelProfileId: fallbackId || null, behaviorProfileId: behaviorId, policyProfileId: policyId, evidence }); setEvidence(""); await load(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Release could not be published."); }
    finally { setPending(false); }
  }
  async function activate(id: string) {
    setPending(true); setError(null);
    try { await activateAgentRelease(id); await load(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Release could not be activated."); }
    finally { setPending(false); }
  }
  async function migrateTask() {
    setPending(true); setError(null);
    try { await assignTaskAgentRelease(migrationReleaseId, migrationTaskId.trim(), migrationReason.trim()); setMigrationTaskId(""); setMigrationReason(""); await load(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Task release could not be migrated."); }
    finally { setPending(false); }
  }

  return <section className="space-y-4" aria-labelledby="release-heading">
    <div><h2 id="release-heading" className="text-xl font-semibold">Agent Releases</h2><p className="text-sm text-muted-foreground">Publish immutable model, behavior and policy snapshots. Changing the default affects new tasks only; existing tasks keep their assigned release.</p></div>
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    {(!behaviors.length || !policies.length) && <Card><CardContent className="flex items-center justify-between gap-3 p-4"><p className="text-sm">Create version 1 of the bounded default behavior and policy before publishing.</p><Button disabled={pending} onClick={() => void createDefaults()}>Create defaults</Button></CardContent></Card>}
    <div className="grid gap-4 lg:grid-cols-2"><Card><CardHeader><CardTitle>Create behavior version</CardTitle></CardHeader><CardContent className="space-y-3"><label className="text-sm">Profile name<input className="mt-1 w-full rounded border px-3 py-2" value={behaviorName} onChange={(event) => setBehaviorName(event.target.value)} /></label><label className="text-sm">Additional instructions<textarea className="mt-1 min-h-28 w-full rounded border px-3 py-2" value={behaviorGuidance} onChange={(event) => setBehaviorGuidance(event.target.value)} placeholder="Tone, terminology and questioning style. Business permissions cannot be changed here." /></label><div className="flex justify-end"><Button disabled={pending || !behaviorName.trim()} onClick={() => void createBehaviorVersion()}>Save immutable behavior</Button></div></CardContent></Card>
    <Card><CardHeader><CardTitle>Create policy version</CardTitle></CardHeader><CardContent className="space-y-3"><label className="text-sm">Profile name<input className="mt-1 w-full rounded border px-3 py-2" value={policyName} onChange={(event) => setPolicyName(event.target.value)} /></label><label className="text-sm">Max output tokens<input type="number" min={100} max={4000} className="mt-1 w-full rounded border px-3 py-2" value={policyTokens} onChange={(event) => setPolicyTokens(Number(event.target.value))} /></label><label className="text-sm">Data egress<select className="mt-1 w-full rounded border px-3 py-2" value={policyEgress} onChange={(event) => setPolicyEgress(event.target.value as typeof policyEgress)}><option value="configured_endpoint">Configured endpoint</option><option value="local_only">Local only</option></select></label><div className="flex justify-end"><Button disabled={pending || !policyName.trim() || policyTokens < 100 || policyTokens > 4000} onClick={() => void createPolicyVersion()}>Save immutable policy</Button></div></CardContent></Card></div>
    <Card><CardHeader><CardTitle>Publish qualified release</CardTitle></CardHeader><CardContent className="grid gap-3 sm:grid-cols-2">
      <label className="text-sm">Release name<input className="mt-1 w-full rounded border px-3 py-2" value={name} onChange={(event) => setName(event.target.value)} /></label>
      <label className="text-sm">Primary model<select className="mt-1 w-full rounded border px-3 py-2" value={modelId} onChange={(event) => setModelId(event.target.value)}><option value="">Select</option>{models.filter((item) => item.enabled).map((item) => <option key={item.id} value={item.id}>{item.name} · {item.model}</option>)}</select></label>
      <label className="text-sm">Fallback model (optional)<select className="mt-1 w-full rounded border px-3 py-2" value={fallbackId} onChange={(event) => setFallbackId(event.target.value)}><option value="">None</option>{models.filter((item) => item.enabled && item.id !== modelId).map((item) => <option key={item.id} value={item.id}>{item.name} · {item.model}</option>)}</select></label>
      <label className="text-sm">Behavior version<select className="mt-1 w-full rounded border px-3 py-2" value={behaviorId} onChange={(event) => setBehaviorId(event.target.value)}><option value="">Select</option>{behaviors.map((item) => <option key={item.id} value={item.id}>{item.name} v{item.version}</option>)}</select></label>
      <label className="text-sm">Policy version<select className="mt-1 w-full rounded border px-3 py-2" value={policyId} onChange={(event) => setPolicyId(event.target.value)}><option value="">Select</option>{policies.map((item) => <option key={item.id} value={item.id}>{item.name} v{item.version}</option>)}</select></label>
      <label className="text-sm sm:col-span-2">Qualification evidence<input className="mt-1 w-full rounded border px-3 py-2" value={evidence} onChange={(event) => setEvidence(event.target.value)} placeholder="Evaluation run, supported scenarios and date" /></label>
      <div className="sm:col-span-2 flex justify-end"><Button disabled={pending || !name || !modelId || !behaviorId || !policyId || evidence.trim().length < 8} onClick={() => void publish()}>Publish immutable release</Button></div>
    </CardContent></Card>
    <div className="grid gap-3 md:grid-cols-2">{releases.map((release) => <Card key={release.id}><CardHeader><CardTitle className="flex justify-between gap-3"><span>{release.name} v{release.version}</span><span className="text-xs">{release.isDefault ? "DEFAULT" : release.status.toUpperCase()}</span></CardTitle></CardHeader><CardContent className="space-y-2 text-sm"><p>{release.providerType} · {release.model}</p><p>Behavior: {release.behaviorProfile.name} v{release.behaviorProfile.version}</p><p>Policy: {release.policyProfile.name} v{release.policyProfile.version}</p><p>Fallback: {release.fallbackModel ?? "none"}</p><Button disabled={pending || release.isDefault} onClick={() => void activate(release.id)}>Use for new tasks</Button></CardContent></Card>)}</div>
    {releases.length > 0 && <Card><CardHeader><CardTitle>Explicit task migration</CardTitle></CardHeader><CardContent className="grid gap-3 sm:grid-cols-2"><p className="text-sm text-muted-foreground sm:col-span-2">The selected release becomes effective at the next turn. Confirmed task state is retained and the change is audited.</p><label className="text-sm">Task ID<input className="mt-1 w-full rounded border px-3 py-2" value={migrationTaskId} onChange={(event) => setMigrationTaskId(event.target.value)} /></label><label className="text-sm">Target release<select className="mt-1 w-full rounded border px-3 py-2" value={migrationReleaseId} onChange={(event) => setMigrationReleaseId(event.target.value)}><option value="">Select</option>{releases.map((item) => <option key={item.id} value={item.id}>{item.name} v{item.version}</option>)}</select></label><label className="text-sm sm:col-span-2">Reason<input className="mt-1 w-full rounded border px-3 py-2" value={migrationReason} onChange={(event) => setMigrationReason(event.target.value)} placeholder="Why this existing task should switch models" /></label><div className="sm:col-span-2 flex justify-end"><Button disabled={pending || !migrationReleaseId || !migrationTaskId.trim() || migrationReason.trim().length < 8} onClick={() => void migrateTask()}>Migrate on next turn</Button></div></CardContent></Card>}
    {audit.length > 0 && <Card><CardHeader><CardTitle>Recent release activity</CardTitle></CardHeader><CardContent className="space-y-3">{audit.slice(0, 10).map((item) => <div key={item.id} className="rounded border p-3 text-sm"><div className="flex flex-wrap items-center justify-between gap-2"><strong>{item.action.replaceAll("_", " ")}</strong><span className="text-xs text-muted-foreground">{new Date(item.createdAt).toLocaleString()}</span></div><p className="mt-1 break-words">{item.reason}</p><p className="mt-1 text-xs text-muted-foreground">Release {item.releaseId} · {item.actor}</p></div>)}</CardContent></Card>}
    {!releases.length && <p className="text-sm text-muted-foreground">No published release yet. Runtime remains on the environment default until a qualified release is activated.</p>}
  </section>;
}
