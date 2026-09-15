import { authorizedUserFetch } from "@/lib/auth-client";

export type WorkflowEvent = {
  id: string;
  sequence: number;
  event_type: string;
  phase: string;
  payload: Record<string, unknown>;
  created_at: string;
};

export async function getWorkflowEvents(runId: string, after = 0): Promise<WorkflowEvent[]> {
  const response = await authorizedUserFetch(`/api/v1/rental-workflows/${encodeURIComponent(runId)}/events?after=${after}`);
  if (!response.ok) throw new Error(`Workflow events unavailable (${response.status}).`);
  const payload = await response.json() as { items: WorkflowEvent[] };
  return payload.items;
}

export async function streamWorkflowEvents(
  runId: string,
  after: number,
  onEvent: (event: WorkflowEvent) => void,
  signal?: AbortSignal,
): Promise<number> {
  const response = await authorizedUserFetch(`/api/v1/rental-workflows/${encodeURIComponent(runId)}/events/stream`, {
    headers: { "Last-Event-ID": String(after) },
    signal,
  });
  if (!response.ok || !response.body) throw new Error(`Workflow stream unavailable (${response.status}).`);
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let cursor = after;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const frames = buffer.split("\n\n");
    buffer = frames.pop() ?? "";
    for (const frame of frames) {
      const id = frame.split("\n").find((line) => line.startsWith("id: "))?.slice(4);
      const data = frame.split("\n").find((line) => line.startsWith("data: "))?.slice(6);
      if (!id || !data) continue;
      const event = JSON.parse(data) as WorkflowEvent;
      cursor = Number(id);
      onEvent(event);
    }
  }
  return cursor;
}
