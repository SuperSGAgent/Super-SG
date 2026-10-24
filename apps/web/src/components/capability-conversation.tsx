"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { useConversationProgress, type PendingConversation } from "@/hooks/use-conversation-progress";
import { useAuth } from "@/components/auth-provider";
import { authorizedUserFetch } from "@/lib/auth-client";
import { createUserTask, getUserTask, listUserTasks, type UserTask, type UserTaskType, type TaskConversationMessage } from "@/lib/user-task-api";

export function CapabilityConversation({ taskType, title, welcome }: {
  taskType: UserTaskType; title: string; welcome: string;
}) {
  const auth = useAuth();
  const [loadedKey, setLoadedKey] = useState("");
  const [task, setTask] = useState<UserTask | null>(null);
  const [tasks, setTasks] = useState<UserTask[]>([]);
  const [messages, setMessages] = useState<TaskConversationMessage[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [pendingConversation, setPendingConversation] = useState<PendingConversation | null>(null);
  const progressLabel = useConversationProgress(pendingConversation, auth.session?.user.id);
  const [error, setError] = useState<string | null>(null);
  const owner = useRef(auth.session?.user.id);
  useEffect(() => { owner.current = auth.session?.user.id; }, [auth.session?.user.id]);

  useEffect(() => {
    if (auth.loading || auth.isGuest) return;
    let active = true;
    const requested = new URLSearchParams(window.location.search).get("task");
    void listUserTasks(taskType, "active").then(async (items) => {
      if (!active) return;
      setTasks(items);
      const selected = requested ? await getUserTask(requested) : items[0];
      if (!active) return;
      if (selected && selected.taskType !== taskType) throw new Error("会话类型不匹配，请从历史记录选择正确会话。");
      setTask(selected ?? null);
      setMessages(selected?.conversationMessages ?? []);
      setLoadedKey(`${auth.session?.user.id}:${taskType}`); setBusy(false);
    }).catch(() => { if (active) setError("会话暂时无法加载，请刷新后重试。"); });
    return () => { active = false; };
  }, [auth.loading, auth.isGuest, auth.session?.user.id, taskType]);

  async function choose(id: string) {
    const currentOwner = owner.current;
    setError(null);
    try {
      const selected = await getUserTask(id);
      if (currentOwner !== owner.current) return;
      if (selected.taskType !== taskType) throw new Error("错误会话类型");
      setTask(selected); setMessages(selected.conversationMessages);
      window.history.replaceState(null, "", `${window.location.pathname}?task=${encodeURIComponent(id)}`);
    } catch { if (currentOwner === owner.current) setError("会话无法加载，请刷新重试。"); }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !input.trim()) return;
    const currentOwner = owner.current;
    const message = input.trim();
    setBusy(true); setError(null);
    try {
      const selected = task ?? await createUserTask(taskType, title, {});
      if (currentOwner !== owner.current) return;
      setTask(selected);
      const clientMessageId = crypto.randomUUID();
      setPendingConversation({ taskId: selected.id, messageId: clientMessageId });
      const response = await authorizedUserFetch(`/api/v1/conversations/${encodeURIComponent(selected.id)}/turns`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message, client_message_id: clientMessageId, base_revision: selected.capabilityRevision }),
      });
      if (!response.ok) throw new Error(response.status === 409 ? "会话已更新或该功能尚未启用，请刷新重试。" : "本次未能完成，请稍后重试；原有条件保留。");
      const result = await response.json() as { reply: string; final_answer_valid: boolean };
      if (currentOwner !== owner.current) return;
      const updated = await getUserTask(selected.id);
      if (currentOwner !== owner.current) return;
      setTask(updated); setMessages(updated.conversationMessages);
      if (!result.final_answer_valid) throw new Error(result.reply);
      setInput("");
      const refreshed = await listUserTasks(taskType, "active");
      if (currentOwner !== owner.current) return;
      setTasks(refreshed);
      window.history.replaceState(null, "", `${window.location.pathname}?task=${encodeURIComponent(selected.id)}`);
    } catch (cause) {
      if (currentOwner === owner.current) setError(cause instanceof Error ? cause.message : "本次未能完成，请稍后重试。");
    } finally { if (currentOwner === owner.current) { setBusy(false); setPendingConversation(null); } }
  }

  if (auth.loading) return <p>正在加载…</p>;
  if (auth.isGuest) return <section><h1 className="text-xl font-semibold">{title}</h1><p>请先登录后使用。</p></section>;
  if (loadedKey !== `${auth.session?.user.id}:${taskType}`) return <p role={error ? "alert" : "status"}>{error ?? "正在加载会话…"}</p>;
  return <section className="mx-auto flex w-full max-w-3xl flex-col gap-4 p-4">
    <header className="flex flex-wrap items-center justify-between gap-3"><h1 className="text-xl font-semibold">{title}</h1>
      <button disabled={busy} className="rounded-lg border px-3 py-2" onClick={() => {
        setTask(null); setMessages([]); setInput(""); setError(null);
        window.history.replaceState(null, "", window.location.pathname);
      }}>新对话</button></header>
    {tasks.length > 0 && <label className="flex min-w-0 items-center gap-2 text-sm">历史会话
      <select disabled={busy} value={task?.id ?? ""} onChange={(event) => void choose(event.target.value)} className="min-w-0 max-w-full rounded-lg border p-2">
        <option value="" disabled>选择会话</option>{tasks.map((item) => <option key={item.id} value={item.id}>{item.title} · {new Date(item.lastActivityAt).toLocaleString()}</option>)}
      </select></label>}
    <div role="log" aria-live="polite" className="flex flex-col gap-4 break-words">
      {messages.length === 0 && <p className="rounded-xl bg-muted p-4">{welcome}</p>}
      {messages.map((message) => <article key={message.id} className={`whitespace-pre-wrap rounded-xl p-4 ${message.role === "user" ? "bg-primary/10" : "bg-muted"}`}><span className="mb-1 block text-xs text-muted-foreground">{message.role === "user" ? "你" : "Super"}</span>{message.content}</article>)}
    </div>
    {busy && <p role="status" className="text-sm text-muted-foreground">{progressLabel}</p>}
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    <form onSubmit={(event) => void submit(event)} className="flex flex-col gap-2">
      <label htmlFor="capability-message" className="sr-only">消息</label>
      <textarea id="capability-message" disabled={busy} maxLength={4000} rows={3} value={input} onChange={(event) => setInput(event.target.value)} className="w-full rounded-xl border p-3" placeholder="直接说说你的需要…" />
      <button type="submit" disabled={busy || !input.trim()} className="self-end rounded-lg bg-primary px-4 py-2 text-primary-foreground disabled:opacity-50">{busy ? "正在处理…" : "发送"}</button>
    </form>
  </section>;
}
