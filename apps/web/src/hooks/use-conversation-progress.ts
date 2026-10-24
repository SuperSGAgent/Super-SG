"use client";

import { useEffect, useState } from "react";
import { authorizedUserFetch } from "@/lib/auth-client";
import { progressLabels, watchConversationProgress, type ProgressStage } from "@/lib/conversation-progress";

export type PendingConversation = { taskId: string; messageId: string };

export function useConversationProgress(request: PendingConversation | null, owner: string | undefined) {
  const key = request && owner ? `${owner}:${request.taskId}:${request.messageId}` : null;
  const [observed, setObserved] = useState<{ key: string; stage: ProgressStage } | null>(null);
  const taskId = request?.taskId;
  const messageId = request?.messageId;
  useEffect(() => {
    if (!key || !taskId || !messageId) return;
    const controller = new AbortController();
    void watchConversationProgress({ taskId, messageId, signal: controller.signal, fetcher: authorizedUserFetch,
      onStage: (stage) => { if (!controller.signal.aborted) setObserved({ key, stage }); } });
    return () => controller.abort();
  }, [key, taskId, messageId]);
  return progressLabels[observed?.key === key ? observed.stage : "understanding"];
}
