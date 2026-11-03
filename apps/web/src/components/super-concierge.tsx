"use client";

import { useEffect, useRef, useState } from "react";
import { Bot, Home, LoaderCircle, Send, Upload } from "lucide-react";
import { OwnerListingIntake } from "@/components/owner-listing-intake";
import { useAuth } from "@/components/auth-provider";
import { PageHeader } from "@/components/page-header";
import { RentalIntake } from "@/components/rental-intake";
import { VoiceInputButton } from "@/components/voice-input-button";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { routeSuperIntent } from "@/lib/owner-api";
import { loadWorkspaceMode, saveWorkspaceMode } from "@/lib/task-cache";
import { getRentalConversationAccess, rentalAccessMessage } from "@/lib/rental-access";

type Mode = "find_home" | "list_property";

export function SuperConcierge() {
  const auth = useAuth();
  const [mode, setMode] = useState<Mode | null>(null);
  const [openingMessage, setOpeningMessage] = useState<string>();
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [reply, setReply] = useState("你好，我是 Super。你想找房，还是发布自己的房源？");
  const [error, setError] = useState<string | null>(null);
  const [hydrated, setHydrated] = useState(false);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setMode(loadWorkspaceMode());
      setInput(window.sessionStorage.getItem("super-sg-concierge-draft") ?? "");
      setHydrated(true);
    }, 0);
    return () => window.clearTimeout(timer);
  }, []);

  useEffect(() => {
    if (hydrated) window.sessionStorage.setItem("super-sg-concierge-draft", input);
  }, [hydrated, input]);

  function choose(nextMode: Mode, message?: string) {
    if (!mounted.current || auth.loading) return;
    if (nextMode === "list_property" && auth.isGuest) {
      setError("Sign in or create an account before publishing a property. Guest access remains available for rental search and recommendations.");
      return;
    }
    setOpeningMessage(message);
    window.sessionStorage.removeItem("super-sg-concierge-draft");
    setMode(nextMode);
    saveWorkspaceMode(nextMode);
  }

  async function routeMessage(rawMessage: string) {
    const message = rawMessage.trim();
    if (!message || busy || auth.loading) return;
    setBusy(true); setError(null);
    try {
      const access = await getRentalConversationAccess();
      if (!mounted.current) return;
      if (!access.available) {
        setError(rentalAccessMessage(access));
        return;
      }
      const result = await routeSuperIntent(message);
      if (!mounted.current) return;
      if (result.intent === "unclear") setReply(`${result.reply}\n\n请明确告诉我：你是要找房，还是要发布房源？`);
      else choose(result.intent, message);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Super 暂时无法响应。"); }
    finally { setBusy(false); }
  }

  async function route() { await routeMessage(input); }

  if (!hydrated) return <div className="flex min-h-64 items-center justify-center gap-2 text-sm text-muted-foreground"><LoaderCircle className="size-4 animate-spin" />正在恢复你的任务…</div>;

  if (mode) return <>
    <div className="mb-4 flex items-center justify-between gap-3"><p className="text-sm text-muted-foreground">当前任务：{mode === "find_home" ? "寻找房源" : "发布房源"}</p><Button variant="outline" size="sm" onClick={() => { setMode(null); setOpeningMessage(undefined); saveWorkspaceMode(null); }}>切换任务</Button></div>
    {mode === "find_home" ? <RentalIntake embedded initialUserMessage={openingMessage} /> : <OwnerListingIntake initialUserMessage={openingMessage} />}
  </>;

  return <>
    <PageHeader eyebrow="Super concierge" title="一个入口，处理所有租房需求" description="直接告诉 Super 你要找房还是发布房源，它会自动进入对应流程。" />
    <Card className="mx-auto max-w-3xl"><CardHeader><CardTitle className="flex items-center gap-2"><Bot className="size-5 text-primary" />Super</CardTitle><CardDescription>你的完整描述会原样带入后续对话，不需要重复输入。</CardDescription></CardHeader><CardContent className="space-y-5">
      <div className="min-h-40 rounded-2xl bg-muted p-4 text-sm leading-6 whitespace-pre-wrap">{reply}</div>
      <div className="grid gap-3 sm:grid-cols-2"><Button variant="outline" className="h-auto justify-start gap-3 p-4" onClick={() => choose("find_home")}><Home className="size-5" /><span className="text-left"><span className="block font-medium">我要找房</span><span className="text-xs text-muted-foreground">按预算、通勤和生活偏好匹配</span></span></Button><Button variant="outline" className="h-auto justify-start gap-3 p-4" onClick={() => choose("list_property")}><Upload className="size-5" /><span className="text-left"><span className="block font-medium">我要发布房源</span><span className="text-xs text-muted-foreground">{auth.isGuest ? "登录账户后可录入并发布" : "通过聊天录入资料和媒体"}</span></span></Button></div>
      {error && <div role="alert" className="space-y-2 text-sm text-destructive"><p>{error}</p>{auth.isGuest && <Button type="button" variant="outline" onClick={() => window.dispatchEvent(new Event("super-sg:sign-in"))}>登录账号</Button>}</div>}
      <div className="flex gap-2"><input value={input} onChange={(event) => setInput(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") void route(); }} placeholder="例如：我在 NUS 找合租 / 我有一间房要出租…" className="min-w-0 flex-1 rounded-xl border px-4 py-3 text-sm" /><VoiceInputButton disabled={busy} onError={setError} onTranscript={async (text) => { setInput(text); await routeMessage(text); }} /><Button onClick={() => void route()} disabled={busy || !input.trim()}>{busy ? <LoaderCircle className="animate-spin" /> : <Send />}</Button></div>
    </CardContent></Card>
  </>;
}
