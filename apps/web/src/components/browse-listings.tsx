"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { ExternalLink, ImageOff, LoaderCircle, Search, SlidersHorizontal, X } from "lucide-react";
import { PageHeader } from "@/components/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { getOneShotRentalFilter, loadMoreSearch, runSearch } from "@/lib/search-api";
import type { SearchSession } from "@/lib/search-api";
import type { MockListing, RentalConstraint } from "@/lib/listing-types";

export function BrowseListings() {
  const [query, setQuery] = useState("");
  const [session, setSession] = useState<SearchSession | null>(null);
  const [constraints, setConstraints] = useState<RentalConstraint[]>([]);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedListing, setSelectedListing] = useState<MockListing | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);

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
      const parsed = await getOneShotRentalFilter(`这是浏览页的一次性筛选请求。请提取当前已明确的信息，不要补充未提供的条件：${value}`);
      setConstraints(parsed.constraints);
      setSession(await runSearch(parsed.constraints, parsed.profile));
    } catch (cause) { setError(cause instanceof Error ? cause.message : "智能筛选失败。"); }
    finally { setBusy(false); }
  }

  const listings = useMemo(() => session?.listings ?? [], [session]);

  return <>
    <PageHeader eyebrow="Listing browser" title="浏览全部房源" description="传统房源列表搭配自然语言智能筛选；也可以返回 Super 聊天获得逐步咨询。" />
    <Card className="mb-6"><CardContent className="space-y-4 p-4 sm:p-5">
      <div className="flex gap-2"><div className="relative min-w-0 flex-1"><Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" /><input value={query} onChange={(event) => setQuery(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") void smartFilter(); }} placeholder="例如：NUS 附近合租，预算 1800，要有家具和图片…" className="w-full rounded-xl border py-3 pl-10 pr-4 text-sm" /></div><Button onClick={() => void smartFilter()} disabled={busy || !query.trim()}>{busy ? <LoaderCircle className="animate-spin" /> : <SlidersHorizontal />}智能筛选</Button></div>
      <div className="flex flex-wrap gap-2">{constraints.map((item) => <Badge key={`${item.kind}-${item.value}`} variant={item.strength === "hard" ? "default" : "outline"}>{item.label}: {item.value}</Badge>)}{constraints.length > 0 && <Button variant="ghost" size="sm" onClick={() => { setQuery(""); void loadAll(); }}><X className="size-3" />清除筛选</Button>}</div>
      <p className="text-xs text-muted-foreground">AI 负责理解搜索文字；价格、户型、租住方式和媒体要求仍由数据库规则确定性筛选。</p>
    </CardContent></Card>
    {error && <p className="mb-4 rounded-lg bg-destructive/10 p-3 text-sm text-destructive">{error}</p>}
    {busy && !session ? <div className="grid min-h-48 place-items-center text-sm text-muted-foreground"><LoaderCircle className="mr-2 inline size-4 animate-spin" />正在载入房源…</div> : <>
      <div className="mb-4 flex items-center justify-between"><p className="text-sm text-muted-foreground">已显示 {listings.length} / {session?.total ?? listings.length} 条房源，按匹配度排列</p><Link href="/rentals" className="rounded-lg border px-3 py-1.5 text-sm font-medium">与 Super 对话</Link></div>
      {listings.length === 0 ? <Card><CardContent className="grid min-h-48 place-items-center text-center text-sm text-muted-foreground">没有符合当前条件的房源，请放宽预算、区域或媒体要求。</CardContent></Card> : <><div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">{listings.map((listing) => <Card key={listing.id} className="overflow-hidden">
        {listing.media?.[0] ? <button type="button" className="relative block w-full overflow-hidden text-left" onClick={() => setSelectedListing(listing)} aria-label={`查看 ${listing.title} 详情`}><img src={listing.media[0].url} alt={listing.title} className="aspect-video w-full object-cover transition duration-200 hover:scale-[1.02]" />{listing.media[0].scope === "development" && <Badge className="absolute bottom-2 left-2" variant="outline">项目参考图</Badge>}{listing.media.length > 1 && <Badge className="absolute bottom-2 right-2">{listing.media.length} 张照片</Badge>}</button> : <button type="button" className="grid aspect-video w-full place-items-center bg-muted text-muted-foreground" onClick={() => setSelectedListing(listing)} aria-label={`查看 ${listing.title} 详情`}><ImageOff className="size-7" /></button>}
        <CardHeader className="space-y-2"><div className="flex items-start justify-between gap-2"><CardTitle className="text-base leading-6">{listing.title}</CardTitle><Badge variant="outline">{listing.recommendationScore ?? 0}%</Badge></div><p className="text-sm text-muted-foreground">{listing.area}</p></CardHeader>
        <CardContent className="space-y-3"><div className="flex flex-wrap gap-3 text-sm"><strong>S${listing.price.toLocaleString()}/月</strong><span>{listing.bedrooms === 0 ? "Studio" : `${listing.bedrooms} 房`}</span><span>{listing.propertyType}</span>{listing.floorAreaSqft && <span>{listing.floorAreaSqft.toLocaleString()} sqft</span>}</div>{listing.recommendationReasons?.slice(0, 2).map((reason) => <p key={reason} className="text-xs text-muted-foreground">• {reason}</p>)}<div className="flex flex-wrap gap-2"><Button variant="outline" onClick={() => setSelectedListing(listing)}>查看详情和照片</Button>{listing.sourceUrl && <a className="inline-flex items-center gap-1 rounded-lg border px-3 py-1.5 text-sm font-medium" href={listing.sourceUrl} target="_blank" rel="noreferrer">查看来源 <ExternalLink className="size-3" /></a>}</div></CardContent>
      </Card>)}</div>{session?.nextCursor && <div className="mt-6 flex justify-center"><Button variant="outline" disabled={loadingMore} onClick={() => { setLoadingMore(true); setError(null); void loadMoreSearch(session).then(setSession).catch((cause) => setError(cause instanceof Error ? cause.message : "无法载入更多房源。")).finally(() => setLoadingMore(false)); }}>{loadingMore ? <LoaderCircle className="animate-spin" /> : null}载入更多房源</Button></div>}</>}
    </>}
    {selectedListing && <ListingDetails listing={selectedListing} onClose={() => setSelectedListing(null)} />}
  </>;
}

function ListingDetails({ listing, onClose }: { listing: MockListing; onClose: () => void }) {
  const [photoIndex, setPhotoIndex] = useState(0);
  const images = listing.media?.filter((item) => item.type === "image") ?? [];

  useEffect(() => {
    function closeOnEscape(event: KeyboardEvent) { if (event.key === "Escape") onClose(); }
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [onClose]);

  return <div className="fixed inset-0 z-50 grid place-items-center bg-black/60 p-3 backdrop-blur-sm sm:p-6" role="presentation" onMouseDown={(event) => { if (event.currentTarget === event.target) onClose(); }}>
    <section role="dialog" aria-modal="true" aria-labelledby="listing-detail-title" className="max-h-[92vh] w-full max-w-5xl overflow-y-auto rounded-2xl border bg-background shadow-2xl">
      <div className="sticky top-0 z-10 flex items-start justify-between gap-4 border-b bg-background/95 p-4 backdrop-blur sm:p-5"><div className="min-w-0"><p className="text-xs font-medium uppercase tracking-[0.18em] text-muted-foreground">Listing details</p><h2 id="listing-detail-title" className="mt-1 break-words text-xl font-semibold">{listing.title}</h2><p className="mt-1 text-sm text-muted-foreground">{listing.area}</p></div><Button variant="ghost" size="icon" onClick={onClose} aria-label="关闭房源详情"><X /></Button></div>
      <div className="grid min-w-0 gap-6 p-4 sm:p-6 lg:grid-cols-[minmax(0,1.45fr)_minmax(18rem,0.75fr)]">
        <div className="min-w-0 space-y-3">{images[photoIndex] ? <a href={images[photoIndex].url} target="_blank" rel="noreferrer" className="block overflow-hidden rounded-xl bg-muted">
          {/* Listing media hosts are runtime-defined and cannot use a static next/image allowlist. */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={images[photoIndex].url} alt={`${listing.title} 照片 ${photoIndex + 1}`} className="max-h-[62vh] w-full object-contain" /></a> : <div className="grid aspect-video place-items-center rounded-xl bg-muted text-muted-foreground"><ImageOff className="size-10" /></div>}
          {images.length > 1 && <div className="grid grid-cols-4 gap-2 sm:grid-cols-6">{images.map((image, index) => <button type="button" key={`${image.url}-${index}`} onClick={() => setPhotoIndex(index)} className={`overflow-hidden rounded-lg border-2 ${index === photoIndex ? "border-primary" : "border-transparent"}`} aria-label={`查看照片 ${index + 1}`}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={image.url} alt="" className="aspect-square w-full object-cover" loading="lazy" /></button>)}</div>}
          {images.length > 0 && <p className="text-center text-xs text-muted-foreground">点击大图可在新窗口查看原始尺寸 · {photoIndex + 1}/{images.length}</p>}
        </div>
        <div className="min-w-0 space-y-5"><div className="rounded-xl border bg-muted/20 p-4"><p className="text-2xl font-semibold">S${listing.price.toLocaleString()}<span className="text-sm font-normal text-muted-foreground"> / 月</span></p><dl className="mt-4 grid grid-cols-2 gap-3 text-sm"><Detail label="租住类型" value={listing.bedrooms === 0 ? "Studio" : `${listing.bedrooms} 房`} /><Detail label="房产类型" value={listing.propertyType} /><Detail label="最多入住" value={listing.maxOccupants == null ? "NA" : `${listing.maxOccupants} pax`} /><Detail label="面积" value={listing.floorAreaSqft ? `${listing.floorAreaSqft.toLocaleString()} sqft` : "NA"} /><Detail label="家具" value={listing.furnishing ?? "NA"} /><Detail label="Availability" value={listing.moveInAvailable ?? "NA"} /></dl></div>
          <div><h3 className="font-semibold">房源描述</h3><p className="mt-2 whitespace-pre-wrap break-words text-sm leading-6 text-muted-foreground">{listing.description || "该房源暂未提供详细描述。"}</p></div>
          {listing.recommendationReasons && listing.recommendationReasons.length > 0 && <div><h3 className="font-semibold">推荐理由</h3><ul className="mt-2 space-y-1 text-sm text-muted-foreground">{listing.recommendationReasons.map((reason) => <li key={reason}>• {reason}</li>)}</ul></div>}
          {listing.sourceUrl && <a className="inline-flex w-full items-center justify-center gap-2 rounded-lg border px-4 py-2 text-sm font-medium" href={listing.sourceUrl} target="_blank" rel="noreferrer">查看原始房源 <ExternalLink className="size-4" /></a>}
        </div>
      </div>
    </section>
  </div>;
}

function Detail({ label, value }: { label: string; value: string | number }) {
  return <div className="min-w-0"><dt className="text-xs text-muted-foreground">{label}</dt><dd className="mt-1 break-words font-medium">{value}</dd></div>;
}
