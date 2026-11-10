"use client";

import { useAuth } from "@/components/auth-provider";
import { getRentalConversationAccess, rentalAccessMessage, type RentalConversationAccess } from "@/lib/rental-access";
import { useConversationProgress, type PendingConversation } from "@/hooks/use-conversation-progress";
import { SelectionAdvicePanel } from "@/components/selection-advice";
import { rentalValueLabel } from "@/lib/search-api";

import { RejectListingButton, TaskFeedbackPanel } from "@/components/listing-feedback-controls";
import { RenterMemoryPanel } from "@/components/renter-memory-panel";
import { ProtectedMedia } from "@/components/protected-media";
import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import Link from "next/link";
import { formatRentalReply } from "@/lib/rental-feedback";
import { useRouter } from "next/navigation";
import { AlertTriangle, ArrowRight, Bot, Check, ExternalLink, History, ImageIcon, LoaderCircle, Plus, Send, UserRound } from "lucide-react";
import { PageHeader } from "@/components/page-header";
import { VoiceInputButton } from "@/components/voice-input-button";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { recommendationCandidates, isHistoricalSearchSession, getCurrentRecommendation, getRentalChatReply, saveSearchSession, searchSessionFromRecommendation } from "@/lib/search-api";
import type { SearchSession } from "@/lib/search-api";
import type { RentalConstraint } from "@/lib/listing-types";
import { clearTaskCache, loadTaskCache, saveTaskCache } from "@/lib/task-cache";
import { createUserTask, getUserTask, listUserTasks, updateUserTask, type UserTask } from "@/lib/user-task-api";
import { cn } from "@/lib/utils";

type Constraint = RentalConstraint & { id: number };
type ChatMessage = { id: string | number; role: "assistant" | "user"; text: string };
type RentalTaskState = Record<string, unknown> & {
  messages: ChatMessage[];
  input: string;
  constraints: Constraint[];
  searchSession: SearchSession | null;
};

const initialMessage = "你好，我是你的租房顾问。可以先说说你想找什么样的住处，以及最在意的条件。我会根据你的情况确认关键需求，再一起比较合适的选择。";

export function RentalIntake({ initialUserMessage, embedded = false }: { initialUserMessage?: string; embedded?: boolean }) {
  const router = useRouter();
  const [messages, setMessages] = useState<ChatMessage[]>([{ id: 1, role: "assistant", text: initialMessage }]);
  const [input, setInput] = useState("");
  const [constraints, setConstraints] = useState<Constraint[]>([]);
  const [sending, setSending] = useState(false);
  const [pendingConversation, setPendingConversation] = useState<PendingConversation | null>(null);
  const auth = useAuth();
  const progressOwner = auth.session?.user.id;
  const [accessSnapshot, setAccessSnapshot] = useState<{ owner?: string; taskId?: string; access: RentalConversationAccess } | null>(null);
  const progressLabel = useConversationProgress(pendingConversation, progressOwner);
  const [feedbackBusy, setFeedbackBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [searchSession, setSearchSession] = useState<SearchSession | null>(null);
  const [task, setTask] = useState<UserTask<RentalTaskState> | null>(null);
  const [hydrated, setHydrated] = useState(false);
  const [saveWarning, setSaveWarning] = useState<string | null>(null);
  const historical = isHistoricalSearchSession(searchSession);
  const activeSearchRef = useRef<SearchSession | null>(null);
  const updateSearchSession = useCallback((value: SearchSession | null) => {
    activeSearchRef.current = value;
    setSearchSession(value);
  }, []);
  const initialSent = useRef(false);
  const chatCardRef = useRef<HTMLElement | null>(null);
  const historyRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    const card = chatCardRef.current;
    if (!card || !hydrated) return;
    const measure = () => {
      const top = Math.max(0, Math.round(card.getBoundingClientRect().top + window.scrollY));
      const value = `${top}px`;
      if (card.style.getPropertyValue("--rental-chat-top") !== value) card.style.setProperty("--rental-chat-top", value);
    };
    measure();
    const observer = new ResizeObserver(measure);
    if (card.parentElement?.parentElement) observer.observe(card.parentElement.parentElement);
    window.addEventListener("resize", measure);
    return () => { observer.disconnect(); window.removeEventListener("resize", measure); };
  }, [hydrated]);
  useEffect(() => {
    const history = historyRef.current;
    if (history) history.scrollTop = history.scrollHeight;
  }, [messages, sending, searchSession]);
  const taskRef = useRef<UserTask<RentalTaskState> | null>(null);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const conversationAccess = accessSnapshot?.owner === progressOwner && accessSnapshot?.taskId === task?.id ? accessSnapshot?.access : null;

  useEffect(() => {
    let active = true;
    if (!progressOwner) return;
    void getRentalConversationAccess(task?.id).then((access) => {
      if (active) setAccessSnapshot({ owner: progressOwner, taskId: task?.id, access });
    }).catch(() => {
      if (active) setAccessSnapshot({ owner: progressOwner, taskId: task?.id, access: { available: false, code: "ACCESS.UNAVAILABLE", sign_in_required: false } });
    });
    return () => { active = false; };
  }, [progressOwner, task?.id]);

  function snapshot(overrides: Partial<RentalTaskState> = {}): RentalTaskState {
    return { messages, input, constraints, searchSession, ...overrides };
  }

  const restoreCachedState = useCallback((state: RentalTaskState) => {
    if (Array.isArray(state.messages) && state.messages.length) setMessages(state.messages);
    if (typeof state.input === "string") setInput(state.input);
    if (Array.isArray(state.constraints)) setConstraints(state.constraints);
    updateSearchSession(state.searchSession ?? null);
  }, [updateSearchSession]);

  const restoreRemoteTask = useCallback((remote: UserTask<RentalTaskState>) => {
    if (remote.conversationMessages.length) {
      setMessages([
        { id: "opening", role: "assistant", text: initialMessage },
        ...remote.conversationMessages.map((message) => ({ id: message.id, role: message.role, text: message.content })),
      ]);
    } else if (Array.isArray(remote.state.messages) && remote.state.messages.length) {
      setMessages(remote.state.messages);
    }
    setInput(typeof remote.state.input === "string" ? remote.state.input : "");
    setConstraints(remote.preferenceConstraints.map((item, index) => ({ ...item, id: index + 1 })) as Constraint[]);
    updateSearchSession(remote.state.searchSession ?? null);
  }, [updateSearchSession]);

  const onFeedbackChanged = useCallback(async (taskId: string, feedbackRevision?: number) => {
    if (taskRef.current?.id !== taskId) return;
    if (feedbackRevision != null && (activeSearchRef.current?.recommendation?.binding.feedback_revision ?? 0) !== feedbackRevision) updateSearchSession(null);
    try {
      const updated = await getUserTask<RentalTaskState>(taskId);
      if (taskRef.current?.id !== taskId) return;
      const previous = activeSearchRef.current;
      taskRef.current = updated; setTask(updated);
      restoreRemoteTask(updated);
      updateSearchSession(previous && previous.preferenceRevision === updated.preferenceRevision && (previous.recommendation?.binding.feedback_revision ?? 0) === updated.feedbackRevision ? previous : null);
      setSaveWarning(null);
    } catch (cause) {
      updateSearchSession(null);
      setSaveWarning("推荐已停止展示；任务刷新失败，请重试，不会撤销已保存的反馈。");
      throw cause;
    }
  }, [restoreRemoteTask, updateSearchSession]);

  async function persist(state: RentalTaskState, title?: string, status?: "active" | "completed") {
    if (!mounted.current) return;
    saveTaskCache("find_home", state, taskRef.current);
    try {
      const current = taskRef.current;
      const updated = current
        ? await updateUserTask(current, state, { title, status })
        : await createUserTask("find_home", title ?? "寻找房源", state);
      if (!mounted.current) return;
      taskRef.current = updated;
      setTask(updated);
      saveTaskCache("find_home", state, updated);
      setSaveWarning(null);
    } catch (cause) {
      if (!mounted.current) return;
      setSaveWarning(cause instanceof Error ? cause.message : "任务已保存在此浏览器，但暂时未同步到账户。" );
    }
  }

  useEffect(() => {
    let active = true;
    void (async () => {
      const cached = loadTaskCache<RentalTaskState>("find_home");
      if (cached?.state) restoreCachedState(cached.state);
      try {
        let remote: UserTask<RentalTaskState> | null = null;
        if (cached?.taskId) remote = await getUserTask<RentalTaskState>(cached.taskId);
        else if (!cached) remote = (await listUserTasks("find_home", "active"))[0] as UserTask<RentalTaskState> | undefined ?? null;
        if (active && remote) {
          taskRef.current = remote;
          setTask(remote);
          restoreRemoteTask(remote);
          let restoredSearchSession = remote.state.searchSession ?? null;
          const recommendation = await getCurrentRecommendation(remote.id);
          if (active && recommendation) {
            const restored = searchSessionFromRecommendation(
              recommendation,
              remote.preferenceConstraints as RentalConstraint[],
              (remote.state.searchSession?.profile ?? "general") as SearchSession["profile"],
            );
            updateSearchSession(restored);
            saveSearchSession(restored);
            restoredSearchSession = restored;
          }
          if (active) saveTaskCache("find_home", { ...remote.state, searchSession: restoredSearchSession }, remote);
        }
      } catch (cause) {
        if (active) updateSearchSession(null);
        if (active && cached?.state) setSaveWarning(cause instanceof Error ? cause.message : "使用本地缓存恢复了任务；账户同步暂时不可用。" );
      } finally { if (active) setHydrated(true); }
    })();
    return () => { active = false; };
  }, [restoreCachedState, restoreRemoteTask, updateSearchSession]);

  useEffect(() => {
    if (hydrated) saveTaskCache("find_home", snapshot(), task);
    // Browser cache intentionally follows every user-visible state change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hydrated, messages, input, constraints, searchSession, task]);

  async function sendMessage(event?: FormEvent, preset?: string) {
    event?.preventDefault();
    const text = (preset ?? input).trim();
    if (!text || sending || feedbackBusy || auth.loading) return;
    setSending(true);
    try {
      const access = await getRentalConversationAccess(taskRef.current?.id);
      if (!mounted.current) return;
      setAccessSnapshot({ owner: progressOwner, taskId: taskRef.current?.id, access });
      if (!access.available) {
        setInput(text);
        setError(rentalAccessMessage(access));
        setSending(false);
        return;
      }
    } catch (cause) {
      setInput(text);
      setError(cause instanceof Error ? cause.message : "租房顾问暂不可用，你的输入未提交。");
      setSending(false);
      return;
    }
    setInput("");
    setError(null);
    setSending(true);
    const clientMessageId = crypto.randomUUID();
    const chatHistory = [...messages, { id: clientMessageId, role: "user" as const, text }];
    setMessages(chatHistory);
    const title = taskRef.current ? undefined : text.slice(0, 80);
    await persist(snapshot({ messages: chatHistory, input: "" }), title);
    if (!mounted.current) return;
    try {
      const currentTask = taskRef.current;
      if (!currentTask) throw new Error("Unable to create the rental task. Please try again.");
      setPendingConversation({ taskId: currentTask.id, messageId: clientMessageId });
      const response = await getRentalChatReply(text, currentTask.id, clientMessageId, currentTask.preferenceRevision);
      if (!mounted.current) return;
      const incoming = response.constraints.map((item, index) => ({ ...item, id: index + 1 }));
      // The API response is the complete current snapshot. Replacing it is
      // essential: merging would resurrect constraints the user just removed.
      setConstraints(incoming);
      const recommendationSession = response.recommendation
        ? searchSessionFromRecommendation(response.recommendation, incoming, response.profile)
        : null;
      if (recommendationSession) saveSearchSession(recommendationSession);
      updateSearchSession(recommendationSession);
      const replyMessage = { id: `${clientMessageId}:assistant`, role: "assistant" as const, text: formatRentalReply(response.reply, response.model, response.extractionStatus) };
      const replied = [...chatHistory, replyMessage];
      setMessages(replied);
      await persist(snapshot({ messages: replied, input: "", constraints: incoming, searchSession: recommendationSession }));
    } catch (cause: unknown) {
      if (!mounted.current) return;
      if (taskRef.current) {
        try {
          const remote = await getUserTask<RentalTaskState>(taskRef.current.id);
          if (!mounted.current) return;
          taskRef.current = remote;
          setTask(remote);
          restoreRemoteTask(remote);
          saveTaskCache("find_home", remote.state, remote);
        } catch { /* Keep the original chat error. */ }
      }
      setInput(text); // Keep the failed text for explicit retry, never auto-resubmit409.
      setError(cause instanceof Error ? cause.message : "暂时无法连接租房顾问。");
      setPendingConversation(null);
      setSending(false);
      return;
    }
    setPendingConversation(null);
    setSending(false);
  }

  useEffect(() => {
    if (hydrated && initialUserMessage && !initialSent.current && messages.length === 1) {
      initialSent.current = true;
      void sendMessage(undefined, initialUserMessage);
    }
    // The ref guarantees this routed opening message is submitted only once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hydrated, initialUserMessage]); // send the routed opening message once after restore

  async function startNewTask() {
    if (sending || feedbackBusy) return;
    setSending(true);
    clearTaskCache("find_home");
    taskRef.current = null;
    setTask(null);
    setMessages([{ id: 1, role: "assistant", text: initialMessage }]);
    setInput("");
    setConstraints([]);
    updateSearchSession(null);
    setError(null);
    setSaveWarning(null);
    initialSent.current = true;
    try {
      await persist({ messages: [{ id: 1, role: "assistant", text: initialMessage }], input: "", constraints: [], searchSession: null });
      if (taskRef.current) restoreRemoteTask(taskRef.current);
    } finally { setSending(false); }
  }

  if (!hydrated) return <div className="flex min-h-64 items-center justify-center gap-2 text-sm text-muted-foreground"><LoaderCircle className="size-4 animate-spin" />正在恢复对话和任务进度…</div>;

  return <>
    {!embedded && <PageHeader eyebrow="Rental concierge" title="像聊天一样找到合适的房子" description="告诉我你的想法，我会逐步确认需求，再为你筛选匹配的房源。" />}
    {conversationAccess && !conversationAccess.available && <div role="status" className="mb-4 space-y-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900"><p>{rentalAccessMessage(conversationAccess)}</p><div className="flex flex-wrap gap-2">{conversationAccess.sign_in_required && <Button type="button" variant="outline" onClick={() => window.dispatchEvent(new Event("super-sg:sign-in"))}>登录账号</Button>}<Link href="/rentals/browse" className={buttonVariants({ variant: "outline", size: "sm" })}>浏览房源</Link></div></div>}
    <div className="mb-5"><RenterMemoryPanel key={task?.id ?? "new"} task={task} /></div>
    <TaskFeedbackPanel task={task} onChanged={onFeedbackChanged} onBusy={setFeedbackBusy} />
    {task && task.feedbackRevision > 0 && !searchSession && <div role="status" className="mb-5 space-y-2 rounded-lg border p-3 text-sm"><p>房源反馈已保存。旧推荐已停止展示；如愿意，可说明原因。不会自动改动其他需求或长期记忆。</p><Button type="button" variant="outline" size="sm" disabled={sending || feedbackBusy} onClick={() => void sendMessage(undefined, "请按当前需求重新匹配并推荐房源")}>按当前需求重新匹配</Button></div>}
    <div className="rental-workspace grid min-w-0 items-start gap-5 xl:grid-cols-[minmax(0,1fr)_clamp(16rem,22vw,22rem)]">
      <Card ref={chatCardRef} className="rental-chat-card min-w-0 overflow-hidden">
        <CardHeader className="shrink-0 border-b bg-muted/20"><div className="flex items-start justify-between gap-3"><div><CardTitle className="flex items-center gap-2"><Bot className="size-5 text-primary" />租房顾问</CardTitle><CardDescription className="mt-1">可以用中文、英文或中英混合描述，不需要填写表格。</CardDescription></div><div className="flex gap-2"><Link href="/tasks" className={buttonVariants({ variant: "ghost", size: "sm" })}><History />记录</Link><Button type="button" variant="outline" size="sm" onClick={() => void startNewTask()} disabled={sending || feedbackBusy}><Plus />新任务</Button></div></div></CardHeader>
        <CardContent className="flex min-h-0 flex-1 flex-col gap-4 overflow-hidden p-4 sm:p-6">
          <div ref={historyRef} className="min-h-0 flex-1 space-y-4 overflow-y-auto overscroll-contain" aria-label="租房对话记录" role="log" aria-live="polite" tabIndex={0}>
            {messages.map((message) => <div key={message.id} className={`flex gap-3 ${message.role === "user" ? "justify-end" : "justify-start"}`}>
              {message.role === "assistant" && <div className="mt-1 flex size-8 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary"><Bot className="size-4" /></div>}
              <div className={`min-w-0 max-w-[85%] whitespace-pre-wrap break-words rounded-2xl px-4 py-3 text-sm leading-6 ${message.role === "user" ? "rounded-br-md bg-primary text-primary-foreground" : "rounded-bl-md bg-muted"}`}>{message.text}</div>
              {message.role === "user" && <div className="mt-1 flex size-8 shrink-0 items-center justify-center rounded-full bg-secondary"><UserRound className="size-4" /></div>}
            </div>)}
            {sending && <div role="status" className="flex items-center gap-2 text-sm text-muted-foreground"><LoaderCircle className="size-4 animate-spin" />{progressLabel}</div>}
            {searchSession && (!searchSession.recommendation?.advisor || searchSession.listings.length > 0 || historical) && <div className="space-y-3" aria-label="聊天推荐房源">
              {historical && <div role="status" className="space-y-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800"><p>历史推荐 · 请重新匹配。以下结果未按当前规则验证，不能视为当前确认匹配。</p><Button type="button" variant="outline" size="sm" disabled={sending || feedbackBusy} onClick={() => sendMessage(undefined, "请按当前需求重新匹配并推荐房源")}>按当前需求重新匹配</Button></div>}
              {!historical && searchSession.recommendation && <p className="text-sm">{searchSession.recommendation.advisor ? `主要推荐 ${searchSession.recommendation.confirmed_matches.length} · 取舍候选 ${searchSession.recommendation.alternatives?.length ?? 0} · 待核实 ${searchSession.recommendation.needs_confirmation.length} · 初步浏览 ${searchSession.recommendation.preview?.length ?? 0}` : `确认匹配 ${searchSession.recommendation.confirmed_matches.length} · 待确认 ${searchSession.recommendation.needs_confirmation.length}`}</p>}
              {!historical && <SelectionAdvicePanel advice={searchSession.recommendation?.selection_advice} />}
              {searchSession.recommendation?.high_impact_disclosures.map((item) => <div key={item} className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800"><AlertTriangle className="mt-0.5 size-4 shrink-0" /><span>{item}</span></div>)}
              {searchSession.recommendation?.relaxation_proposals.length ? <div className="space-y-2 rounded-lg border p-3"><p className="text-sm font-medium">可选择的放宽建议（不会自动应用）</p>{searchSession.recommendation.relaxation_proposals.map((proposal) => <Button key={proposal.proposal_id} type="button" variant="outline" size="sm" onClick={() => sendMessage(undefined, proposal.acceptance_message)} disabled={sending || feedbackBusy}>{proposal.label}</Button>)}</div> : null}
              {searchSession.searchWasBroadened && <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800"><AlertTriangle className="mt-0.5 size-4 shrink-0" /><span>这些是扩大搜索范围后的候选，不代表已满足目标地点或通勤要求。</span></div>}
              {searchSession.listings
                .filter((listing) => !searchSession.recommendation || recommendationCandidates(searchSession.recommendation).some((item) => item.listing.listing_id === listing.id))
                .toSorted((left, right) => {
                  const ordered = searchSession.recommendation ? recommendationCandidates(searchSession.recommendation).map((item) => item.listing.listing_id) : [];
                  return ordered.length ? ordered.indexOf(left.id) - ordered.indexOf(right.id) : (right.media?.length ?? 0) - (left.media?.length ?? 0);
                })
                .slice(0, searchSession.recommendation?.advisor ? 6 : 3)
                .map((listing) => {
                  const confirmed = !historical && searchSession.recommendation?.confirmed_matches.some((item) => item.listing.listing_id === listing.id);
                  const advice = !historical ? searchSession.recommendation?.selection_advice : null;
                  return <Card key={listing.id} className="overflow-hidden border-primary/20">
                  {listing.media?.length ? <div className="grid grid-cols-2 gap-1 bg-muted">
                    {listing.media.slice(0, 2).map((media, index) => <ProtectedMedia key={`${media.mediaId}-${index}`} id={media.mediaId} type={media.type} alt={`${listing.title} 房源图片 ${index + 1}`} className="aspect-video h-full w-full object-cover" />)}
                  </div> : <div className="flex aspect-[2/1] items-center justify-center gap-2 bg-muted text-sm text-muted-foreground"><ImageIcon className="size-5" />暂无可验证图片</div>}
                  <CardContent className="space-y-2 p-4">
                    {advice?.status === "recommended" && advice.first_choice_id === listing.id && confirmed && <p className="text-sm font-semibold text-primary">建议优先核对 · 不代表替你决定</p>}
                    {advice?.status === "recommended" && advice.alternative_ids.includes(listing.id) && <p className="text-xs font-medium">可比较的备选 · 请留意以下取舍</p>}
                    <div className="flex items-start justify-between gap-3"><div><p className="font-semibold">{listing.title}</p><p className="text-sm text-muted-foreground">{listing.area}</p><p className={cn("mt-1 text-xs font-medium", confirmed ? "text-emerald-700" : "text-amber-700")}>{historical ? "历史推荐 · 请重新匹配" : searchSession.recommendation?.advisor?.action === "preview" ? "初步浏览 · 尚未确认适合" : listing.advisorGroup === "alternative" ? "取舍候选 · 价格或软偏好有差异" : confirmed ? "主要候选 · 广告条件对照" : "待核实 · 部分条件缺少证据"}</p></div><p className="shrink-0 font-semibold">{listing.rentVerified === false ? "月租待核实" : `S$${listing.price.toLocaleString()}/月`}</p></div>
                    {!historical && searchSession.recommendation?.advisor && <ul className="space-y-1 text-xs text-muted-foreground">{listing.recommendationReasons?.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
                    {!historical && !searchSession.recommendation?.advisor && listing.screening?.decisions.filter((decision) => ["UNKNOWN", "UNSUPPORTED", "SOFT_MISS"].includes(decision.status)).map((decision) => <p key={decision.criterionId} className="text-xs text-amber-800">{decision.explanation}</p>)}
                    {!historical && searchSession.normalizedListings.find((item) => item.listing_id === listing.id)?.match_reasons.filter((reason) => reason.code === "SOFT_LOCATION_MATCHED").map((reason) => <p key={reason.code} className="text-xs text-muted-foreground">{reason.explanation}</p>)}
                    {listing.media?.some((media) => media.scope === "development") && <p className="text-xs text-amber-700">含项目/建筑参考图，不代表该出租单元室内实拍。</p>}
                    {!historical && task && searchSession.recommendation && <RejectListingButton task={task} recommendation={searchSession.recommendation} listingId={listing.id} disabled={sending || feedbackBusy} onChanged={onFeedbackChanged} onBusy={setFeedbackBusy} />}
                    <div className="flex flex-wrap gap-2">
                      {listing.sourceUrl && <a className={cn(buttonVariants({ variant: "outline", size: "sm" }))} href={listing.sourceUrl} target="_blank" rel="noreferrer">核对房源来源<ExternalLink className="size-3" /></a>}
                      {listing.media?.find((media) => media.sourceUrl)?.sourceUrl && <a className={cn(buttonVariants({ variant: "ghost", size: "sm" }))} href={listing.media.find((media) => media.sourceUrl)?.sourceUrl ?? "#"} target="_blank" rel="noreferrer">核对图片来源<ExternalLink className="size-3" /></a>}
                    </div>
                  </CardContent>
                </Card>;})}
              <Button type="button" className="w-full" onClick={() => router.push("/rentals/results")}>查看完整匹配依据与全部房源<ArrowRight className="size-4" /></Button>
            </div>}
          </div>
          {saveWarning && <p role="status" className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800">{saveWarning}</p>}
          {error && <p role="alert" className="rounded-lg bg-destructive/10 px-3 py-2 text-sm text-destructive">{error}</p>}
          <div className="flex flex-wrap gap-2">
            {["我是 NUS 学生，想找合租", "我是上班族，在 Paya Lebar 工作", "一家三口想整租两房"].map((prompt) => <Button key={prompt} type="button" variant="outline" size="sm" onClick={() => sendMessage(undefined, prompt)} disabled={sending || feedbackBusy}>{prompt}</Button>)}
          </div>
          <form onSubmit={sendMessage} className="flex shrink-0 gap-2"><input value={input} onChange={(event) => setInput(event.target.value)} placeholder="例如：我想在 NUS 附近租房，预算 2000…" aria-label="发送租房需求" className="min-w-0 flex-1 rounded-xl border border-input bg-background px-4 py-3 text-sm shadow-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/25" /><VoiceInputButton disabled={sending || feedbackBusy} onError={setError} onTranscript={(text) => sendMessage(undefined, text)} /><Button type="submit" size="icon-lg" aria-label="发送" disabled={!input.trim() || sending || feedbackBusy}>{sending ? <LoaderCircle className="animate-spin" /> : <Send />}</Button></form>
        </CardContent>
      </Card>
      <Card className="min-w-0 xl:max-h-[calc(100dvh-10rem)] xl:overflow-y-auto"><CardHeader><CardTitle>已确认的需求</CardTitle><CardDescription>{constraints.length ? "会随着聊天自动更新" : "还没有提取到条件"}</CardDescription></CardHeader><CardContent className="space-y-3">{constraints.length ? constraints.map((item) => <div key={item.field ?? `${item.kind}:${item.label}`} className="flex items-start gap-2 rounded-lg border p-3 text-sm"><Check className="mt-0.5 size-4 shrink-0 text-emerald-600" /><div><p className="font-medium">{item.label}</p><p className="text-muted-foreground">{rentalValueLabel(item.value)}</p></div></div>) : <p className="text-sm text-muted-foreground">你说出预算、区域、房型后，我会在这里整理出来。</p>}<div className="border-t pt-3 text-xs text-muted-foreground"><ArrowRight className="mr-1 inline size-3" />条件确认后会在聊天中展示匹配房源</div></CardContent></Card>
    </div>
  </>;
}
