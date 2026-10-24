export const progressLabels = {
  starting: "正在准备…",
  understanding: "正在理解你的需要…",
  retrieving: "正在查找可用信息…",
  checking_travel: "正在核对交通路线…",
  validating: "正在核对资料并整理答复…",
  ready: "答复已完成，正在载入…",
  failed: "本次处理已结束，正在载入结果…",
} as const;

export type ProgressStage = keyof typeof progressLabels;

// Only coarse server-confirmed stages. No partial LLM answer or tool payloads.
export async function watchConversationProgress({ taskId, messageId, signal, fetcher, onStage,
  pause = (ms: number) => new Promise<void>((resolve) => {
    const finish = () => { clearTimeout(timer); signal.removeEventListener("abort", finish); resolve(); };
    const timer = setTimeout(finish, ms);
    signal.addEventListener("abort", finish, { once: true });
    if (signal.aborted) finish();
  }),
}: {
  taskId: string; messageId: string; signal: AbortSignal;
  fetcher: (path: string, init: RequestInit) => Promise<Response>;
  onStage: (stage: ProgressStage) => void;
  pause?: (ms: number) => Promise<void>;
}) {
  for (let poll = 0; poll < 45 && !signal.aborted; poll++) {
    try {
      const response = await fetcher(`/api/v1/user-tasks/${encodeURIComponent(taskId)}/conversation-progress?client_message_id=${encodeURIComponent(messageId)}`, { signal, cache: "no-store" });
      if (signal.aborted || [401, 403, 404].includes(response.status)) return;
      if (response.ok) {
        const result = await response.json() as { stage?: string };
        if (signal.aborted) return;
        if (result.stage && Object.hasOwn(progressLabels, result.stage)) {
          const stage = result.stage as ProgressStage;
          onStage(stage);
          if (stage === "ready" || stage === "failed") return;
        }
      }
    } catch { if (signal.aborted) return; /* Progress failure must not replay the message. */ }
    await pause(poll < 5 ? 1000 : 2000);
  }
}
