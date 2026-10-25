/** Decode API codes without retrying mutations or hiding conflict semantics. */
export async function chatFailure(response: Response): Promise<Error> {
  let code = "";
  try { code = ((await response.json()) as { detail?: { code?: string } }).detail?.code ?? ""; } catch { /* Non-JSON gateway error. */ }
  const messages: Record<string, string> = {
    "TOOL.EXECUTION_TIMEOUT": "通勤查询超时了，尚未得到路线结果。请稍后重试。",
    "WORKFLOW.BUDGET_EXHAUSTED": "这次查询未能在时限内完成，尚未保存本轮需求。请稍后重试。",
    "PREFERENCE.REVISION_CONFLICT": "任务已在其他页面更新，已重新读取最新状态。请检查后重新发送。",
    "PREFERENCE.MESSAGE_ID_REUSED": "这条请求编号已用于另一条消息，请重新发送。",
    "WORKFLOW.IN_PROGRESS": "上一条消息仍在处理中，请等待完成后再发送。",
  };
  return new Error(messages[code] ?? `租房顾问暂时无法完成请求（${response.status}${code ? `，${code}` : ""}），请稍后重试。`);
}
