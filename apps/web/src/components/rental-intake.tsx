"use client";

import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { useRouter } from "next/navigation";
import { AlertTriangle, ArrowRight, Bot, Check, ExternalLink, ImageIcon, LoaderCircle, Send, UserRound } from "lucide-react";
import { PageHeader } from "@/components/page-header";
import { VoiceInputButton } from "@/components/voice-input-button";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { getRentalChatReply, runSearch, saveSearchSession } from "@/lib/search-api";
import type { SearchSession } from "@/lib/search-api";
import type { RentalConstraint } from "@/lib/listing-types";
import { cn } from "@/lib/utils";

type Constraint = RentalConstraint & { id: number };
type ChatMessage = { id: number; role: "assistant" | "user"; text: string };

const initialMessage = "你好，我是你的租房顾问。你是学生、上班族还是为家庭找房？另外想整租还是合租？我会根据你的情况逐步了解预算、通勤和居住偏好，再为你匹配。";

export function RentalIntake({ initialUserMessage, embedded = false }: { initialUserMessage?: string; embedded?: boolean }) {
  const router = useRouter();
  const [messages, setMessages] = useState<ChatMessage[]>([{ id: 1, role: "assistant", text: initialMessage }]);
  const [input, setInput] = useState("");
  const [constraints, setConstraints] = useState<Constraint[]>([]);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [searchSession, setSearchSession] = useState<SearchSession | null>(null);
  const initialSent = useRef(false);

  async function sendMessage(event?: FormEvent, preset?: string) {
    event?.preventDefault();
    const text = (preset ?? input).trim();
    if (!text || sending) return;
    setInput("");
    setError(null);
    setSearchSession(null);
    setSending(true);
    let next = constraints;
    let profile: "student" | "professional" | "family" | "general" = "general";
    const chatHistory = [...messages, { id: messages.length + 1, role: "user" as const, text }];
    setMessages(chatHistory);
    try {
      const response = await getRentalChatReply(chatHistory.map((item) => ({ role: item.role, content: item.text })), constraints);
      profile = response.profile;
      const incoming = response.constraints.map((item, index) => ({ ...item, id: index + 1 }));
      // The API response is the complete current snapshot. Replacing it is
      // essential: merging would resurrect constraints the user just removed.
      next = incoming;
      setConstraints(next);
      setMessages((current) => [...current, { id: current.length + 1, role: "assistant", text: `${response.reply}\n\n— ${response.model} AI` }]);
      if (!response.ready) {
        setSending(false);
        return;
      }
    } catch (cause: unknown) {
      setError(cause instanceof Error ? cause.message : "暂时无法连接租房顾问。");
      setSending(false);
      return;
    }
    const hasSearchLocation = next.some((item) => ["area", "school", "workplace"].includes(item.kind));
    if (!hasSearchLocation) {
      setSending(false);
      return;
    }
    const searchConstraints = next;
    void runSearch(searchConstraints, profile).then((session) => {
      const viableCount = session.evaluations.filter((item) => item.status === "viable").length;
      const incompleteCount = session.evaluations.filter((item) => item.status === "incomplete").length;
      const candidateCount = viableCount + incompleteCount;
      if (candidateCount === 0) {
        const rejectedCount = session.evaluations.filter((item) => item.status === "rejected").length;
        setMessages((current) => [...current, {
          id: current.length + 1,
          role: "assistant",
          text: rejectedCount > 0
            ? `目前库存中没有完全符合这些硬性条件的房源。现有 ${rejectedCount} 条候选未通过筛选；例如当前测试房源月租为 S$3,200，高于你的预算。你可以提高预算、调整区域，或告诉我哪些条件可以改为偏好，我会继续帮你筛选。`
            : "目前库存中没有完全符合条件且资料完整的房源。你可以调整预算或区域，我会继续帮你筛选。",
        }]);
        setSending(false);
        return;
      }
      saveSearchSession(session);
      setSearchSession(session);
      setMessages((current) => [...current, {
        id: current.length + 1,
        role: "assistant",
        text: session.searchWasBroadened
          ? `当前库存没有精确位于目标地点的房源。我扩大范围后找到 ${candidateCount} 条没有违反已验证硬条件的候选，其中 ${incompleteCount} 条仍有资料待核实。先给你看房源和图片，地点及通勤必须进一步确认。`
          : `我从当前库存筛出 ${candidateCount} 条候选，其中 ${viableCount} 条通过现有证据验证、${incompleteCount} 条仍有资料待核实。先在这里给你看房源和图片。`,
      }]);
      setSending(false);
    }).catch((cause: unknown) => {
      setSending(false);
      setError(cause instanceof Error ? cause.message : "暂时无法获取房源，请稍后再试。");
    });
  }

  useEffect(() => {
    if (initialUserMessage && !initialSent.current) {
      initialSent.current = true;
      void sendMessage(undefined, initialUserMessage);
    }
    // The ref guarantees this routed opening message is submitted only once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialUserMessage]); // send the routed opening message once

  return <>
    {!embedded && <PageHeader eyebrow="Rental concierge" title="像聊天一样找到合适的房子" description="告诉我你的想法，我会逐步确认需求，再为你筛选匹配的房源。" />}
    <div className="grid min-w-0 gap-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <Card className="overflow-hidden">
        <CardHeader className="border-b bg-muted/20"><CardTitle className="flex items-center gap-2"><Bot className="size-5 text-primary" />租房顾问</CardTitle><CardDescription>可以用中文、英文或中英混合描述，不需要填写表格。</CardDescription></CardHeader>
        <CardContent className="flex min-h-[34rem] flex-col gap-4 p-4 sm:p-6">
          <div className="flex-1 space-y-4" aria-live="polite">
            {messages.map((message) => <div key={message.id} className={`flex gap-3 ${message.role === "user" ? "justify-end" : "justify-start"}`}>
              {message.role === "assistant" && <div className="mt-1 flex size-8 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary"><Bot className="size-4" /></div>}
              <div className={`max-w-[85%] rounded-2xl px-4 py-3 text-sm leading-6 ${message.role === "user" ? "rounded-br-md bg-primary text-primary-foreground" : "rounded-bl-md bg-muted"}`}>{message.text}</div>
              {message.role === "user" && <div className="mt-1 flex size-8 shrink-0 items-center justify-center rounded-full bg-secondary"><UserRound className="size-4" /></div>}
            </div>)}
            {sending && <div className="flex items-center gap-2 text-sm text-muted-foreground"><LoaderCircle className="size-4 animate-spin" />正在为你筛选房源…</div>}
            {searchSession && <div className="space-y-3" aria-label="聊天推荐房源">
              {searchSession.searchWasBroadened && <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800"><AlertTriangle className="mt-0.5 size-4 shrink-0" /><span>这些是扩大搜索范围后的候选，不代表已满足目标地点或通勤要求。</span></div>}
              {searchSession.listings
                .filter((listing) => searchSession.evaluations.find((item) => item.listingId === listing.id)?.status !== "rejected")
                .toSorted((left, right) => (right.media?.length ?? 0) - (left.media?.length ?? 0))
                .slice(0, 3)
                .map((listing) => {
                  const evaluation = searchSession.evaluations.find((item) => item.listingId === listing.id);
                  return <Card key={listing.id} className="overflow-hidden border-primary/20">
                  {listing.media?.length ? <div className="grid grid-cols-2 gap-1 bg-muted">
                    {listing.media.slice(0, 2).map((media, index) => media.type === "image"
                      ? <img key={`${media.url}-${index}`} src={media.url} alt={`${listing.title} 房源图片 ${index + 1}`} className="aspect-video h-full w-full object-cover" />
                      : <video key={`${media.url}-${index}`} src={media.url} controls preload="metadata" className="aspect-video h-full w-full object-cover" />)}
                  </div> : <div className="flex aspect-[2/1] items-center justify-center gap-2 bg-muted text-sm text-muted-foreground"><ImageIcon className="size-5" />暂无可验证图片</div>}
                  <CardContent className="space-y-2 p-4">
                    <div className="flex items-start justify-between gap-3"><div><p className="font-semibold">{listing.title}</p><p className="text-sm text-muted-foreground">{listing.area}</p><p className={cn("mt-1 text-xs font-medium", evaluation?.status === "viable" ? "text-emerald-700" : "text-amber-700")}>{evaluation?.status === "viable" ? "现有硬条件证据通过" : "可能匹配 · 部分资料待核实"}</p></div><p className="shrink-0 font-semibold">S${listing.price.toLocaleString()}/月</p></div>
                    {listing.media?.some((media) => media.scope === "development") && <p className="text-xs text-amber-700">含项目/建筑参考图，不代表该出租单元室内实拍。</p>}
                    <div className="flex flex-wrap gap-2">
                      {listing.sourceUrl && <a className={cn(buttonVariants({ variant: "outline", size: "sm" }))} href={listing.sourceUrl} target="_blank" rel="noreferrer">核对房源来源<ExternalLink className="size-3" /></a>}
                      {listing.media?.find((media) => media.sourceUrl)?.sourceUrl && <a className={cn(buttonVariants({ variant: "ghost", size: "sm" }))} href={listing.media.find((media) => media.sourceUrl)?.sourceUrl ?? "#"} target="_blank" rel="noreferrer">核对图片来源<ExternalLink className="size-3" /></a>}
                    </div>
                  </CardContent>
                </Card>;})}
              <Button type="button" className="w-full" onClick={() => router.push("/rentals/results")}>查看完整匹配依据与全部房源<ArrowRight className="size-4" /></Button>
            </div>}
          </div>
          {error && <p role="alert" className="rounded-lg bg-destructive/10 px-3 py-2 text-sm text-destructive">{error}</p>}
          <div className="flex flex-wrap gap-2">
            {["我是 NUS 学生，想找合租", "我是上班族，在 Paya Lebar 工作", "一家三口想整租两房"].map((prompt) => <Button key={prompt} type="button" variant="outline" size="sm" onClick={() => sendMessage(undefined, prompt)} disabled={sending}>{prompt}</Button>)}
          </div>
          <form onSubmit={sendMessage} className="flex gap-2"><input value={input} onChange={(event) => setInput(event.target.value)} placeholder="例如：我想在 NUS 附近租房，预算 2000…" aria-label="发送租房需求" className="min-w-0 flex-1 rounded-xl border border-input bg-background px-4 py-3 text-sm shadow-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/25" /><VoiceInputButton disabled={sending} onError={setError} onTranscript={(text) => sendMessage(undefined, text)} /><Button type="submit" size="icon-lg" aria-label="发送" disabled={!input.trim() || sending}>{sending ? <LoaderCircle className="animate-spin" /> : <Send />}</Button></form>
        </CardContent>
      </Card>
      <Card className="h-fit"><CardHeader><CardTitle>已确认的需求</CardTitle><CardDescription>{constraints.length ? "会随着聊天自动更新" : "还没有提取到条件"}</CardDescription></CardHeader><CardContent className="space-y-3">{constraints.length ? constraints.map((item) => <div key={item.kind} className="flex items-start gap-2 rounded-lg border p-3 text-sm"><Check className="mt-0.5 size-4 shrink-0 text-emerald-600" /><div><p className="font-medium">{item.label}</p><p className="text-muted-foreground">{item.value}</p></div></div>) : <p className="text-sm text-muted-foreground">你说出预算、区域、房型后，我会在这里整理出来。</p>}<div className="border-t pt-3 text-xs text-muted-foreground"><ArrowRight className="mr-1 inline size-3" />条件确认后会在聊天中展示匹配房源</div></CardContent></Card>
    </div>
  </>;
}
