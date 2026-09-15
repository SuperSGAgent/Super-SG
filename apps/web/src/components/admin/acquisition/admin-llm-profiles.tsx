"use client";

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { activateLLMProfile, createLLMProfile, listLLMProfiles, updateLLMProfile, type LLMProfile, type LLMProfileInput, type LLMProviderType } from "@/lib/admin-llm-api";

const DEFAULT_CAPABILITIES = { structuredOutput: true, jsonObject: true, jsonSchema: false, tools: false, stream: false, vision: false, contextWindow: null };
const EMPTY: LLMProfileInput = { name: "", providerType: "openai", baseUrl: "https://api.openai.com/v1", model: "gpt-5", apiKeyEnv: "OPENAI_API_KEY", enabled: true, capabilities: DEFAULT_CAPABILITIES, pricing: {}, dataEgressPolicy: "configured_endpoint" };
const PRESETS: Record<LLMProviderType, Pick<LLMProfileInput, "baseUrl" | "apiKeyEnv">> = {
  openai: { baseUrl: "https://api.openai.com/v1", apiKeyEnv: "OPENAI_API_KEY" },
  grok: { baseUrl: "https://api.x.ai/v1", apiKeyEnv: "XAI_API_KEY" },
  openai_compatible: { baseUrl: "", apiKeyEnv: null },
  local: { baseUrl: "http://127.0.0.1:11434/v1", apiKeyEnv: null },
};

export function AdminLLMProfiles({ onError }: { onError: (message: string | null) => void }) {
  const [profiles, setProfiles] = useState<LLMProfile[]>([]);
  const [draft, setDraft] = useState<LLMProfileInput>(EMPTY);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    try { setProfiles(await listLLMProfiles()); setError(null); }
    catch (cause) { const message = cause instanceof Error ? cause.message : "AI model profiles could not be loaded."; setError(message); onError(message); }
  }, [onError]);
  useEffect(() => { const timer = window.setTimeout(() => void load(), 0); return () => window.clearTimeout(timer); }, [load]);

  function chooseProvider(providerType: LLMProviderType) { setDraft((current) => ({ ...current, providerType, ...PRESETS[providerType] })); }
  function edit(profile: LLMProfile) { setEditingId(profile.id); setDraft({ name: profile.name, providerType: profile.providerType, baseUrl: profile.baseUrl, model: profile.model, apiKeyEnv: profile.apiKeyEnv, enabled: profile.enabled, capabilities: profile.capabilities, pricing: profile.pricing, dataEgressPolicy: profile.dataEgressPolicy }); }
  async function save() {
    setPending(true);
    try { if (editingId) await updateLLMProfile(editingId, draft); else await createLLMProfile(draft); setEditingId(null); setDraft(EMPTY); await load(); }
    catch (cause) { const message = cause instanceof Error ? cause.message : "AI model profile could not be saved."; setError(message); }
    finally { setPending(false); }
  }
  async function activate(id: string) {
    setPending(true);
    try { await activateLLMProfile(id); await load(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "AI model could not be activated."); }
    finally { setPending(false); }
  }

  return <section className="space-y-4" aria-labelledby="llm-heading">
    <div><h2 id="llm-heading" className="text-xl font-semibold">AI model profiles</h2><p className="text-sm text-muted-foreground">Switch the rental and owner chat agent between OpenAI, Grok, compatible APIs, or a local model. API secrets remain server-side; enter only an environment-variable name.</p></div>
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    <Card><CardHeader><CardTitle>{editingId ? "Edit model profile" : "Add model profile"}</CardTitle></CardHeader><CardContent className="grid gap-3 sm:grid-cols-2">
      <label className="text-sm">Display name<input className="mt-1 w-full rounded border px-3 py-2" value={draft.name} onChange={(event) => setDraft({ ...draft, name: event.target.value })} /></label>
      <label className="text-sm">Provider<select className="mt-1 w-full rounded border px-3 py-2" value={draft.providerType} onChange={(event) => chooseProvider(event.target.value as LLMProviderType)}>{Object.keys(PRESETS).map((value) => <option key={value}>{value}</option>)}</select></label>
      <label className="text-sm sm:col-span-2">OpenAI-compatible base URL<input className="mt-1 w-full rounded border px-3 py-2" value={draft.baseUrl} onChange={(event) => setDraft({ ...draft, baseUrl: event.target.value })} /></label>
      <label className="text-sm">Model<input className="mt-1 w-full rounded border px-3 py-2" value={draft.model} onChange={(event) => setDraft({ ...draft, model: event.target.value })} /></label>
      <label className="text-sm">API key environment variable<input className="mt-1 w-full rounded border px-3 py-2" value={draft.apiKeyEnv ?? ""} onChange={(event) => setDraft({ ...draft, apiKeyEnv: event.target.value || null })} placeholder="Not required for some local models" /></label>
      <label className="text-sm">Data egress<select className="mt-1 w-full rounded border px-3 py-2" value={draft.dataEgressPolicy} onChange={(event) => setDraft({ ...draft, dataEgressPolicy: event.target.value as LLMProfileInput["dataEgressPolicy"] })}><option value="configured_endpoint">Configured endpoint</option><option value="local_only">Local only</option></select></label>
      <label className="text-sm">Input price (µUSD / 1M tokens)<input type="number" min="0" className="mt-1 w-full rounded border px-3 py-2" value={draft.pricing.inputMicrousdPerMillionTokens ?? ""} onChange={(event) => setDraft({ ...draft, pricing: { ...draft.pricing, inputMicrousdPerMillionTokens: event.target.value ? Number(event.target.value) : undefined } })} /></label>
      <label className="text-sm">Output price (µUSD / 1M tokens)<input type="number" min="0" className="mt-1 w-full rounded border px-3 py-2" value={draft.pricing.outputMicrousdPerMillionTokens ?? ""} onChange={(event) => setDraft({ ...draft, pricing: { ...draft.pricing, outputMicrousdPerMillionTokens: event.target.value ? Number(event.target.value) : undefined } })} /></label>
      <div className="space-y-2 text-sm sm:col-span-2"><p className="font-medium">Declared capabilities</p><div className="flex flex-wrap gap-4">{(["structuredOutput", "jsonObject", "jsonSchema", "tools", "stream", "vision"] as const).map((key) => <label key={key} className="flex items-center gap-2"><input type="checkbox" checked={Boolean(draft.capabilities[key])} onChange={(event) => setDraft({ ...draft, capabilities: { ...draft.capabilities, [key]: event.target.checked } })} />{key}</label>)}</div></div>
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={draft.enabled} onChange={(event) => setDraft({ ...draft, enabled: event.target.checked })} />Enabled</label>
      <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => { setEditingId(null); setDraft(EMPTY); }}>Reset</Button><Button disabled={pending || !draft.name || !draft.baseUrl || !draft.model} onClick={() => void save()}>Save profile</Button></div>
    </CardContent></Card>
    <div className="grid gap-3 md:grid-cols-2">{profiles.map((profile) => <Card key={profile.id}><CardHeader><CardTitle className="flex items-center justify-between gap-2"><span>{profile.name}</span><span className="text-xs">{profile.isActive ? "LEGACY ACTIVE" : profile.enabled ? "READY" : "DISABLED"}</span></CardTitle></CardHeader><CardContent className="space-y-2 text-sm"><p>{profile.providerType} · {profile.model}</p><p className="break-all text-muted-foreground">{profile.baseUrl}</p><p>Structured: {profile.capabilities.structuredOutput ? "yes" : "no"} · JSON schema: {profile.capabilities.jsonSchema ? "yes" : "no"}</p><p>Key: {profile.apiKeyEnv ?? "not required"} {profile.apiKeyEnv ? (profile.keyConfigured ? "✓ configured" : "⚠ missing on server") : ""}</p><div className="flex gap-2"><Button variant="outline" onClick={() => edit(profile)}>Edit draft</Button><Button title="Compatibility mode; prefer publishing an Agent Release" disabled={pending || profile.isActive || !profile.enabled || (!!profile.apiKeyEnv && !profile.keyConfigured)} onClick={() => void activate(profile.id)}>Legacy activate</Button></div></CardContent></Card>)}</div>
    {profiles.length === 0 && <p className="text-sm text-muted-foreground">No managed profiles yet. Until one is activated, the server continues using its existing environment-default model.</p>}
  </section>;
}
