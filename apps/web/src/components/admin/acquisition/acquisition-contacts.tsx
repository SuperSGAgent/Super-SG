"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { getRevisionContacts, type RevisionContacts } from "@/lib/acquisition-api";

export function AcquisitionContacts({ itemId, revisionId }: { itemId: string; revisionId: string }) {
  const [result, setResult] = useState<RevisionContacts | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  async function reveal() {
    setPending(true);
    setError(null);
    try {
      const response = await getRevisionContacts(itemId, revisionId);
      if (response.itemId !== itemId || response.revisionId !== revisionId) throw new Error("联系方式版本不一致，请刷新重试。");
      setResult(response);
    } catch {
      setError("无法读取联系方式。需要采集管理员权限；请确认权限后重试。");
    } finally { setPending(false); }
  }
  return <section aria-label="房东联系方式" className="space-y-2 rounded-lg border p-3">
    <h4 className="font-medium">房东联系方式</h4>
    <p className="text-xs text-muted-foreground">仅采集管理员可查看，来自当前房源版本。</p>
    {!result && <Button variant="outline" disabled={pending} onClick={() => void reveal()}>{pending ? "读取中…" : "查看联系方式"}</Button>}
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    {result && <>
      {result.parserVersion.startsWith("shichengzufang-html-") && result.parserVersion !== "shichengzufang-html-v6" && <p className="text-sm text-amber-700">旧版采集记录的联系方式可能不完整。请新建采集任务更新。</p>}
      {Object.values(result.contact).some(Boolean) ? <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
        {([['name', '联系人'], ['phone', '电话'], ['whatsapp', 'WhatsApp'], ['wechat', '微信']] as const).map(([key, label]) => <div className="contents" key={key}><dt>{label}</dt><dd className="break-all whitespace-pre-wrap">{result.contact[key] || "未提供"}</dd></div>)}
      </dl> : <p className="text-sm">此版本未保存联系方式。原网页未提供或旧版采集可能遗漏，可新建任务重新采集。</p>}
      <Button variant="ghost" onClick={() => setResult(null)}>隐藏联系方式</Button>
    </>}
  </section>;
}
