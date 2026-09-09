"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { ExternalLink, ImageOff, LoaderCircle, Search, SlidersHorizontal, X } from "lucide-react";
import { PageHeader } from "@/components/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { getRentalChatReply, runSearch } from "@/lib/search-api";
import type { SearchSession } from "@/lib/search-api";
import type { RentalConstraint } from "@/lib/listing-types";
import { scoreRecommendations } from "@/lib/recommendation-score";

export function BrowseListings() {
  const [query, setQuery] = useState("");
  const [session, setSession] = useState<SearchSession | null>(null);
  const [constraints, setConstraints] = useState<RentalConstraint[]>([]);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function loadAll() {
    setBusy(true); setError(null); setConstraints([]);
    try { setSession(await runSearch([], "general")); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "无法读取房源。"); }
    finally { setBusy(false); }
  }

  useEffect(() => {
    let active = true;
    runSearch([], "general")
      .then((result) => { if (active) setSession(result); })
      .catch((cause) => { if (active) setError(cause instanceof Error ? cause.message : "无法读取房源。"); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, []);

  async function smartFilter() {
    const value = query.trim();
    if (!value || busy) return;
    setBusy(true); setError(null);
    try {
      const parsed = await getRentalChatReply([{ role: "user", content: `这是浏览页的一次性筛选请求。请提取当前已明确的信息，不要补充未提供的条件：${value}` }]);
      setConstraints(parsed.constraints);
      setSession(await runSearch(parsed.constraints, parsed.profile));
    } catch (cause) { setError(cause instanceof Error ? cause.message : "智能筛选失败。"); }
    finally { setBusy(false); }
  }

  const listings = useMemo(() => session ? scoreRecommendations(session.listings, session.constraints, session.profile).sort((a, b) => (b.recommendationScore ?? 0) - (a.recommendationScore ?? 0) || a.price - b.price) : [], [session]);

  return <>
    <PageHeader eyebrow="Listing browser" title="浏览全部房源" description="传统房源列表搭配自然语言智能筛选；也可以返回 Super 聊天获得逐步咨询。" />
    <Card className="mb-6"><CardContent className="space-y-4 p-4 sm:p-5">
      <div className="flex gap-2"><div className="relative min-w-0 flex-1"><Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" /><input value={query} onChange={(event) => setQuery(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") void smartFilter(); }} placeholder="例如：NUS 附近合租，预算 1800，要有家具和图片…" className="w-full rounded-xl border py-3 pl-10 pr-4 text-sm" /></div><Button onClick={() => void smartFilter()} disabled={busy || !query.trim()}>{busy ? <LoaderCircle className="animate-spin" /> : <SlidersHorizontal />}智能筛选</Button></div>
      <div className="flex flex-wrap gap-2">{constraints.map((item) => <Badge key={`${item.kind}-${item.value}`} variant={item.strength === "hard" ? "default" : "outline"}>{item.label}: {item.value}</Badge>)}{constraints.length > 0 && <Button variant="ghost" size="sm" onClick={() => { setQuery(""); void loadAll(); }}><X className="size-3" />清除筛选</Button>}</div>
      <p className="text-xs text-muted-foreground">AI 负责理解搜索文字；价格、户型、租住方式和媒体要求仍由数据库规则确定性筛选。</p>
    </CardContent></Card>
    {error && <p className="mb-4 rounded-lg bg-destructive/10 p-3 text-sm text-destructive">{error}</p>}
    {busy && !session ? <div className="grid min-h-48 place-items-center text-sm text-muted-foreground"><LoaderCircle className="mr-2 inline size-4 animate-spin" />正在载入房源…</div> : <>
      <div className="mb-4 flex items-center justify-between"><p className="text-sm text-muted-foreground">找到 {listings.length} 条房源，按匹配度排列</p><Link href="/rentals" className="rounded-lg border px-3 py-1.5 text-sm font-medium">与 Super 对话</Link></div>
      {listings.length === 0 ? <Card><CardContent className="grid min-h-48 place-items-center text-center text-sm text-muted-foreground">没有符合当前条件的房源，请放宽预算、区域或媒体要求。</CardContent></Card> : <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">{listings.map((listing) => <Card key={listing.id} className="overflow-hidden">
        {listing.media?.[0] ? <div className="relative"><img src={listing.media[0].url} alt={listing.title} className="aspect-video w-full object-cover" />{listing.media[0].scope === "development" && <Badge className="absolute bottom-2 left-2" variant="outline">项目参考图</Badge>}</div> : <div className="grid aspect-video place-items-center bg-muted text-muted-foreground"><ImageOff className="size-7" /></div>}
        <CardHeader className="space-y-2"><div className="flex items-start justify-between gap-2"><CardTitle className="text-base leading-6">{listing.title}</CardTitle><Badge variant="outline">{listing.recommendationScore ?? 0}%</Badge></div><p className="text-sm text-muted-foreground">{listing.area}</p></CardHeader>
        <CardContent className="space-y-3"><div className="flex flex-wrap gap-3 text-sm"><strong>S${listing.price.toLocaleString()}/月</strong><span>{listing.bedrooms === 0 ? "Studio" : `${listing.bedrooms} 房`}</span><span>{listing.propertyType}</span>{listing.floorAreaSqft && <span>{listing.floorAreaSqft.toLocaleString()} sqft</span>}</div>{listing.recommendationReasons?.slice(0, 2).map((reason) => <p key={reason} className="text-xs text-muted-foreground">• {reason}</p>)}{listing.sourceUrl && <a className="inline-flex items-center gap-1 rounded-lg border px-3 py-1.5 text-sm font-medium" href={listing.sourceUrl} target="_blank" rel="noreferrer">查看来源 <ExternalLink className="size-3" /></a>}</CardContent>
      </Card>)}</div>}
    </>}
  </>;
}
