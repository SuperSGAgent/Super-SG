"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Bot, History, ImagePlus, LoaderCircle, Plus, Send, Upload } from "lucide-react";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { VoiceInputButton } from "@/components/voice-input-button";
import { ProtectedMedia } from "@/components/protected-media";
import { withoutMediaUrls } from "@/lib/media-api";
import { useAuth } from "@/components/auth-provider";
import { describeMediaAnalysis, describeOwnerPublication, ownerDraftValidationMessage, ownerChat, publishOwnerListing, uploadListingMedia } from "@/lib/owner-api";
import type { MediaAnalysis, OwnerListingDraft } from "@/lib/owner-api";
import { clearTaskCache, loadTaskCache, saveTaskCache } from "@/lib/task-cache";
import { createUserTask, getUserTask, listUserTasks, updateUserTask, type UserTask } from "@/lib/user-task-api";

type Message = { role: "user" | "assistant"; content: string };
type Media = MediaAnalysis & { id: string; type: "image" | "video"; name: string };
type OwnerTaskState = Record<string, unknown> & {
  messages: Message[];
  input: string;
  media: Media[];
  draft: OwnerListingDraft | null;
  ready: boolean;
  result: string | null;
  uploadSessionId: string;
};

const openingMessage = "你好，我来帮你发布房源。请先告诉我是整租还是单间/合租，以及房源地址或项目名称。";
const optionalRoomFacts = [
  ["landlord_resident", "房东是否同住"],
  ["two_occupants_allowed", "是否接受两人入住"],
  ["utilities_included", "租金是否包含水电网"],
  ["cooking_allowed", "是否允许做饭"],
  ["private_bathroom", "是否独享浴室"],
] as const;

export function OwnerListingIntake({ initialUserMessage }: { initialUserMessage?: string }) {
  const auth = useAuth();
  const [messages, setMessages] = useState<Message[]>([{ role: "assistant", content: openingMessage }]);
  const [input, setInput] = useState("");
  const [media, setMedia] = useState<Media[]>([]);
  const [draft, setDraft] = useState<OwnerListingDraft | null>(null);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [uploadSessionId, setUploadSessionId] = useState(() => crypto.randomUUID());
  const [task, setTask] = useState<UserTask<OwnerTaskState> | null>(null);
  const [hydrated, setHydrated] = useState(false);
  const [saveWarning, setSaveWarning] = useState<string | null>(null);
  const initialSent = useRef(false);
  const taskRef = useRef<UserTask<OwnerTaskState> | null>(null);
  const persistQueueRef = useRef<Promise<void>>(Promise.resolve());
  const persistGenerationRef = useRef(0);

  function snapshot(overrides: Partial<OwnerTaskState> = {}): OwnerTaskState {
    return { messages, input, media, draft, ready, result, uploadSessionId, ...overrides };
  }

  function restore(state: OwnerTaskState) {
    if (Array.isArray(state.messages) && state.messages.length) setMessages(state.messages);
    if (typeof state.input === "string") setInput(state.input);
    if (Array.isArray(state.media)) setMedia(withoutMediaUrls({ media: state.media }).media);
    setDraft(state.draft ?? null);
    setReady(Boolean(state.ready));
    setResult(typeof state.result === "string" ? state.result : null);
    if (typeof state.uploadSessionId === "string" && state.uploadSessionId) setUploadSessionId(state.uploadSessionId);
  }

  async function persist(state: OwnerTaskState, title?: string, status?: "active" | "completed") {
    saveTaskCache("list_property", state, taskRef.current);
    const generation = persistGenerationRef.current;
    const queued = persistQueueRef.current.then(async () => {
      if (generation !== persistGenerationRef.current) return;
      try {
        const current = taskRef.current;
        const updated = current
          ? await updateUserTask(current, state, { title, status })
          : await createUserTask("list_property", title ?? "发布房源", state);
        if (generation !== persistGenerationRef.current) return;
        taskRef.current = updated;
        setTask(updated);
        saveTaskCache("list_property", state, updated);
        setSaveWarning(null);
      } catch (cause) {
        if (generation === persistGenerationRef.current) {
          setSaveWarning(cause instanceof Error ? cause.message : "任务已保存在此浏览器，但暂时未同步到账户。");
        }
      }
    });
    persistQueueRef.current = queued;
    await queued;
  }

  function reviseDraft(next: OwnerListingDraft) {
    setError(null);
    setDraft(next);
    void persist(snapshot({ draft: next }));
  }

  useEffect(() => {
    let active = true;
    void (async () => {
      const cached = loadTaskCache<OwnerTaskState>("list_property");
      if (cached?.state) restore(cached.state);
      try {
        let remote: UserTask<OwnerTaskState> | null = null;
        if (cached?.taskId) remote = await getUserTask<OwnerTaskState>(cached.taskId);
        else if (!cached) remote = (await listUserTasks("list_property", "active"))[0] as UserTask<OwnerTaskState> | undefined ?? null;
        if (active && remote) {
          taskRef.current = remote;
          setTask(remote);
          restore(remote.state);
          saveTaskCache("list_property", remote.state, remote);
        }
      } catch (cause) {
        if (active && cached?.state) setSaveWarning(cause instanceof Error ? cause.message : "使用本地缓存恢复了任务；账户同步暂时不可用。" );
      } finally { if (active) setHydrated(true); }
    })();
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (hydrated) saveTaskCache("list_property", snapshot(), task);
    // Browser cache intentionally follows every user-visible state change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hydrated, messages, input, media, draft, ready, result, uploadSessionId, task]);

  async function send(text = input) {
    const value = text.trim(); if (!value || busy || result) return;
    const next = [...messages, { role: "user" as const, content: value }];
    setMessages(next); setInput(""); setBusy(true); setError(null);
    await persist(snapshot({ messages: next, input: "" }), taskRef.current ? undefined : value.slice(0, 80));
    try {
      const response = await ownerChat(next, taskRef.current?.id, draft);
      const issues = response.field_issues?.map((issue) => issue.message).join("\n");
      const replied = [...next, { role: "assistant" as const, content: `${response.reply}${issues ? `\n\n${issues}` : ""}\n\n— ${response.model} AI` }];
      setMessages(replied);
      setDraft(response.listing); setReady(response.ready);
      await persist(snapshot({ messages: replied, input: "", draft: response.listing, ready: response.ready }));
    } catch (cause) { setError(cause instanceof Error ? cause.message : "聊天失败"); }
    finally { setBusy(false); }
  }

  useEffect(() => {
    if (hydrated && initialUserMessage && !initialSent.current && messages.length === 1) {
      initialSent.current = true;
      void send(initialUserMessage);
    }
    // The ref guarantees this routed opening message is submitted only once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hydrated, initialUserMessage]); // send the routed opening message once after restore

  async function addMedia(files: FileList | null) {
    if (!files?.length || busy || result) return; setBusy(true); setError(null);
    try {
      const added: Media[] = [];
      for (const file of Array.from(files).slice(0, 10)) {
        const uploaded = await uploadListingMedia(file, uploadSessionId);
        added.push({ id: uploaded.id, type: uploaded.media_type, name: file.name, analysis: uploaded.analysis, analysis_status: uploaded.analysis_status, analysis_error_code: uploaded.analysis_error_code });
      }
      setMedia((current) => [...current, ...added]);
      const visualFacts = added.filter((item) => item.analysis).map((item) => `${item.name}：${item.analysis}`).join("\n");
      const notice = `已上传${added.filter((item) => item.type === "image").length}张图片和${added.filter((item) => item.type === "video").length}个视频。${visualFacts ? `视觉模型观察到：\n${visualFacts}\n` : ""}请结合这些媒体信息继续检查还缺什么，不要推测画面外的信息。`;
      const next = [...messages, { role: "user" as const, content: notice }];
      setMessages(next);
      const nextMedia = [...media, ...added];
      await persist(snapshot({ messages: next, media: nextMedia }));
      const draftIssue = ownerDraftValidationMessage(draft);
      if (draftIssue) { setError(`媒体已保存。${draftIssue}`); return; }
      const response = await ownerChat(next, taskRef.current?.id, draft);
      const issues = response.field_issues?.map((issue) => issue.message).join("\n");
      const replied = [...next, { role: "assistant" as const, content: `${response.reply}${issues ? `\n\n${issues}` : ""}\n\n— ${response.model} AI` }];
      setMessages(replied);
      setDraft(response.listing); setReady(response.ready);
      await persist(snapshot({ messages: replied, media: nextMedia, draft: response.listing, ready: response.ready }));
    } catch (cause) { setError(cause instanceof Error ? cause.message : "媒体上传失败"); }
    finally { setBusy(false); }
  }

  async function publish() {
    if (busy || result || !draft || !ready || ownerDraftValidationMessage(draft) || !media.some((item) => item.type === "image")) return;
    setBusy(true); setError(null);
    try {
      const response = await publishOwnerListing(uploadSessionId, media.map((item) => item.id), draft);
      const nextResult = describeOwnerPublication(response);
      setResult(nextResult);
      await persist(snapshot({ result: nextResult }), undefined, "completed");
    }
    catch (cause) { setError(cause instanceof Error ? cause.message : "发布失败"); }
    finally { setBusy(false); }
  }

  function startNewTask() {
    persistGenerationRef.current += 1;
    clearTaskCache("list_property");
    taskRef.current = null;
    setTask(null);
    setMessages([{ role: "assistant", content: openingMessage }]);
    setInput(""); setMedia([]); setDraft(null); setReady(false); setResult(null); setError(null); setSaveWarning(null);
    setUploadSessionId(crypto.randomUUID());
    initialSent.current = true;
  }

  if (!hydrated || auth.loading) return <div className="flex min-h-64 items-center justify-center gap-2 text-sm text-muted-foreground"><LoaderCircle className="size-4 animate-spin" />正在恢复对话和发布进度…</div>;

  if (auth.isGuest) return <Card className="mx-auto max-w-xl"><CardHeader><CardTitle>Sign in to publish a property</CardTitle></CardHeader><CardContent className="space-y-3 text-sm text-muted-foreground"><p>Guest access supports rental search and recommendations. A registered account is required to save owner drafts, upload media, and publish a listing.</p><p>Use <span className="font-medium text-foreground">Guest · Sign in</span> in the header to sign in or create an account.</p></CardContent></Card>;

  const twoPersonPrice = draft?.two_occupant_rent_sgd;
  const conflictingTwoPersonPrice = draft?.two_occupants_allowed === false && twoPersonPrice != null;
  const invalidTwoPersonPrice = twoPersonPrice != null && (!Number.isFinite(Number(twoPersonPrice)) || Number(twoPersonPrice) <= 0);
  const invalidMaxOccupants = draft?.max_occupants != null && (!Number.isInteger(draft.max_occupants) || draft.max_occupants < 1 || draft.max_occupants > 99);

  return <div className="mx-auto grid max-w-5xl gap-5 lg:grid-cols-[1fr_20rem]">
    <Card><CardHeader><div className="flex items-start justify-between gap-3"><CardTitle className="flex items-center gap-2"><Bot className="size-5" />发布房源</CardTitle><div className="flex gap-2"><Link href="/tasks" className={buttonVariants({ variant: "ghost", size: "sm" })}><History />记录</Link><Button variant="outline" size="sm" onClick={startNewTask} disabled={busy}><Plus />新任务</Button></div></div></CardHeader><CardContent className="space-y-4">
      <div className="min-h-96 space-y-3">{messages.map((message, index) => <div key={index} className={`rounded-xl p-3 text-sm whitespace-pre-wrap ${message.role === "user" ? "ml-auto max-w-[80%] bg-primary text-primary-foreground" : "max-w-[85%] bg-muted"}`}>{message.content}</div>)}</div>
      {saveWarning && <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-800">{saveWarning}</p>}{error && <p role="alert" className="text-sm text-destructive">{error}</p>}{result && <p role="status" className="rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800">{result}</p>}
      <div className="flex gap-2"><input className="min-w-0 flex-1 rounded-xl border px-3" value={input} disabled={busy || Boolean(result)} onChange={(event) => setInput(event.target.value)} placeholder="描述房源信息…" /><VoiceInputButton disabled={busy || Boolean(result)} onError={setError} onTranscript={(text) => send(text)} /><Button onClick={() => void send()} disabled={busy || Boolean(result) || !input.trim()}>{busy ? <LoaderCircle className="animate-spin" /> : <Send />}</Button></div>
    </CardContent></Card>
    <Card className="h-fit"><CardHeader><CardTitle>图片与视频</CardTitle></CardHeader><CardContent className="space-y-3">
      <label className="flex cursor-pointer items-center justify-center gap-2 rounded-lg border border-dashed p-4 text-sm"><ImagePlus className="size-4" />上传图片/视频<input className="hidden" type="file" accept="image/jpeg,image/png,image/webp,image/heic,video/mp4,video/webm,video/quicktime" multiple disabled={busy || Boolean(result)} onChange={(event) => void addMedia(event.target.files)} /></label>
      <div className="grid grid-cols-2 gap-2">{media.map((item) => <div key={item.id} className="min-w-0 space-y-2">
        <ProtectedMedia id={item.id} type={item.type} alt={item.name} className="aspect-square rounded object-cover" />
        <p className="break-all text-xs text-muted-foreground">{item.name}</p>
        <p role="status" className={`text-xs ${item.analysis_status && item.analysis_status !== "completed" ? "text-amber-800" : "text-muted-foreground"}`}>{describeMediaAnalysis(item)}</p>
        {item.analysis && <details className="text-xs"><summary className="cursor-pointer">查看视觉描述</summary><p className="mt-2 whitespace-pre-wrap break-words">{item.analysis}</p></details>}
      </div>)}</div>
      {draft && <div className="space-y-3 rounded-lg border p-3" aria-label="房源居住事实确认">
        <h3 className="text-sm font-semibold">入住与居住条件</h3>
        <p className="text-xs text-muted-foreground">请确认已知事实。未知保持待核实；最大入住人数不能代替两人入住许可。</p>
        <label className="block text-sm"><span className="font-medium">最多入住人数（可留空）</span><input className="mt-1 w-full rounded-md border bg-background px-3 py-2" type="number" min="1" max="99" step="1" value={draft.max_occupants ?? ""} disabled={busy || Boolean(result)} onChange={(event) => setDraft({ ...draft, max_occupants: event.target.value ? Number(event.target.value) : null })} onBlur={() => void persist(snapshot({ draft }))} /></label>
        {optionalRoomFacts.map(([field, label]) => <label key={field} className="block text-sm"><span className="font-medium">{label}</span><select className="mt-1 w-full rounded-md border bg-background px-3 py-2" value={draft[field] == null ? "" : String(draft[field])} disabled={busy || Boolean(result)} onChange={(event) => reviseDraft({ ...draft, [field]: event.target.value === "" ? null : event.target.value === "true" })}><option value="">未知，待核实</option><option value="true">是</option><option value="false">否</option></select></label>)}
        <label className="block text-sm"><span className="font-medium">两人入住月租（SGD，可留空）</span><input className="mt-1 w-full rounded-md border bg-background px-3 py-2" type="number" min="0.01" step="0.01" value={twoPersonPrice ?? ""} disabled={busy || Boolean(result)} onChange={(event) => setDraft({ ...draft, two_occupant_rent_sgd: event.target.value || null })} onBlur={() => void persist(snapshot({ draft }))} /></label>
        {(conflictingTwoPersonPrice || invalidTwoPersonPrice || invalidMaxOccupants) && <p role="alert" className="text-xs text-destructive">{conflictingTwoPersonPrice ? "已标记不接受两人入住，请清除两人价格或更正入住政策。" : invalidTwoPersonPrice ? "两人入住月租必须是大于 0 的金额。" : "最多入住人数须为 1 到 99 之间的整数。"}</p>}
      </div>}
      <Button className="w-full" onClick={() => void publish()} disabled={busy || Boolean(result) || !ready || !draft || conflictingTwoPersonPrice || invalidTwoPersonPrice || invalidMaxOccupants || !media.some((item) => item.type === "image")}><Upload className="size-4" />确认并写入数据库</Button>
      <p className="text-xs text-muted-foreground">至少需要一张图片。单个文件最大 50MB。</p>
    </CardContent></Card>
  </div>;
}
