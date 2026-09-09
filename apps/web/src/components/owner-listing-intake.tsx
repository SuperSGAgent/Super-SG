"use client";

import { useEffect, useRef, useState } from "react";
import { Bot, ImagePlus, LoaderCircle, Send, Upload } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { VoiceInputButton } from "@/components/voice-input-button";
import { ownerChat, publishOwnerListing, uploadListingMedia } from "@/lib/owner-api";
import type { OwnerListingDraft } from "@/lib/owner-api";

type Message = { role: "user" | "assistant"; content: string };
type Media = { id: string; type: "image" | "video"; preview: string; name: string; analysis: string | null };

export function OwnerListingIntake({ initialUserMessage }: { initialUserMessage?: string }) {
  const [messages, setMessages] = useState<Message[]>([{ role: "assistant", content: "你好，我来帮你发布房源。请先告诉我是整租还是单间/合租，以及房源地址或项目名称。" }]);
  const [input, setInput] = useState("");
  const [media, setMedia] = useState<Media[]>([]);
  const [draft, setDraft] = useState<OwnerListingDraft | null>(null);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [uploadSessionId] = useState(() => crypto.randomUUID());
  const initialSent = useRef(false);

  async function send(text = input) {
    const value = text.trim(); if (!value || busy) return;
    const next = [...messages, { role: "user" as const, content: value }];
    setMessages(next); setInput(""); setBusy(true); setError(null);
    try {
      const response = await ownerChat(next);
      setMessages([...next, { role: "assistant", content: `${response.reply}\n\n— ${response.model} AI` }]);
      setDraft(response.listing); setReady(response.ready);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "聊天失败"); }
    finally { setBusy(false); }
  }

  useEffect(() => {
    if (initialUserMessage && !initialSent.current) {
      initialSent.current = true;
      void send(initialUserMessage);
    }
    // The ref guarantees this routed opening message is submitted only once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialUserMessage]); // send the routed opening message once

  async function addMedia(files: FileList | null) {
    if (!files?.length) return; setBusy(true); setError(null);
    try {
      const added: Media[] = [];
      for (const file of Array.from(files).slice(0, 10)) {
        const uploaded = await uploadListingMedia(file, uploadSessionId);
        added.push({ id: uploaded.id, type: uploaded.media_type, preview: URL.createObjectURL(file), name: file.name, analysis: uploaded.analysis });
      }
      setMedia((current) => [...current, ...added]);
      const visualFacts = added.filter((item) => item.analysis).map((item) => `${item.name}：${item.analysis}`).join("\n");
      const notice = `已上传${added.filter((item) => item.type === "image").length}张图片和${added.filter((item) => item.type === "video").length}个视频。${visualFacts ? `视觉模型观察到：\n${visualFacts}\n` : ""}请结合这些媒体信息继续检查还缺什么，不要推测画面外的信息。`;
      const next = [...messages, { role: "user" as const, content: notice }];
      setMessages(next);
      const response = await ownerChat(next);
      setMessages([...next, { role: "assistant", content: `${response.reply}\n\n— ${response.model} AI` }]);
      setDraft(response.listing); setReady(response.ready);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "媒体上传失败"); }
    finally { setBusy(false); }
  }

  async function publish() {
    if (!draft || !ready || !media.some((item) => item.type === "image")) return;
    setBusy(true); setError(null);
    try { const response = await publishOwnerListing(uploadSessionId, media.map((item) => item.id), draft); setResult(`房源已写入数据库：${response.listing_id}（${response.media_count} 个媒体文件）`); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "发布失败"); }
    finally { setBusy(false); }
  }

  return <div className="mx-auto grid max-w-5xl gap-5 lg:grid-cols-[1fr_20rem]">
    <Card><CardHeader><CardTitle className="flex items-center gap-2"><Bot className="size-5" />发布房源</CardTitle></CardHeader><CardContent className="space-y-4">
      <div className="min-h-96 space-y-3">{messages.map((message, index) => <div key={index} className={`rounded-xl p-3 text-sm whitespace-pre-wrap ${message.role === "user" ? "ml-auto max-w-[80%] bg-primary text-primary-foreground" : "max-w-[85%] bg-muted"}`}>{message.content}</div>)}</div>
      {error && <p className="text-sm text-destructive">{error}</p>}{result && <p className="rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800">{result}</p>}
      <div className="flex gap-2"><input className="min-w-0 flex-1 rounded-xl border px-3" value={input} onChange={(event) => setInput(event.target.value)} placeholder="描述房源信息…" /><VoiceInputButton disabled={busy} onError={setError} onTranscript={(text) => send(text)} /><Button onClick={() => void send()} disabled={busy || !input.trim()}>{busy ? <LoaderCircle className="animate-spin" /> : <Send />}</Button></div>
    </CardContent></Card>
    <Card className="h-fit"><CardHeader><CardTitle>图片与视频</CardTitle></CardHeader><CardContent className="space-y-3">
      <label className="flex cursor-pointer items-center justify-center gap-2 rounded-lg border border-dashed p-4 text-sm"><ImagePlus className="size-4" />上传图片/视频<input className="hidden" type="file" accept="image/jpeg,image/png,image/webp,image/heic,video/mp4,video/webm,video/quicktime" multiple onChange={(event) => void addMedia(event.target.files)} /></label>
      <div className="grid grid-cols-2 gap-2">{media.map((item) => item.type === "image" ? <img key={item.id} src={item.preview} alt={item.name} className="aspect-square rounded object-cover" /> : <video key={item.id} src={item.preview} controls className="aspect-square rounded object-cover" />)}</div>
      <Button className="w-full" onClick={() => void publish()} disabled={busy || !ready || !draft || !media.some((item) => item.type === "image")}><Upload className="size-4" />确认并写入数据库</Button>
      <p className="text-xs text-muted-foreground">至少需要一张图片。单个文件最大 50MB。</p>
    </CardContent></Card>
  </div>;
}
