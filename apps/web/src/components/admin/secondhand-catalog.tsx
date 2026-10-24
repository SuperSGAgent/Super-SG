"use client";

import { useState, type FormEvent } from "react";
import { useAuth } from "@/components/auth-provider";

export function SecondhandCatalog() {
  const auth = useAuth();
  if (!auth.permissions.includes("admin:data") || !auth.session) return <p role="alert">需要商品资料管理权限。</p>;
  return <ProductImportForm key={auth.session.user.id} token={auth.session.access_token} />;
}

function ProductImportForm({ token }: { token: string }) {
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    setBusy(true); setNotice("");
    try {
      const response = await fetch(`${process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000"}/api/v1/secondhand/catalog/import`, {
        method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({
          source_id: data.get("source_id"), title: data.get("title"), description: data.get("description"),
          category: data.get("category"), condition: data.get("condition"),
          asking_price_sgd: data.get("asking_price_sgd") || null, price_basis: data.get("price_basis"),
          offered_quantity: data.get("offered_quantity") ? Number(data.get("offered_quantity")) : null,
          collection_area: data.get("collection_area") || null, source_url: data.get("source_url") || null,
          source_quote: data.get("source_quote"),
        }),
      });
      if (!response.ok) throw new Error(response.status === 409 ? "来源编号已存在且内容不同，请保留旧记录并使用新的来源编号。" : "导入失败，请检查字段与账号权限。");
      setNotice("已导入当前账号的私有商品库。没有对外发布，也没有联系卖家。"); form.reset();
    } catch (cause) { setNotice(cause instanceof Error ? cause.message : "导入失败。"); }
    finally { setBusy(false); }
  }
  const field = "block w-full rounded-lg border p-2";
  return <section className="mx-auto max-w-2xl space-y-4 p-4"><h1 className="text-xl font-semibold">私有二手商品资料</h1>
    <p className="text-sm text-muted-foreground">只导入你有依据的商品描述和报价。该操作不代表核实在售，也不会发布到外部平台。</p>
    <form onSubmit={(event) => void submit(event)} className="space-y-3">
      <label className="block text-sm">来源编号<input required maxLength={160} name="source_id" className={field} /></label>
      <label className="block text-sm">商品名称<input required maxLength={200} name="title" className={field} /></label>
      <label className="block text-sm">商品描述<textarea maxLength={6000} name="description" className={field} /></label>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <label className="block text-sm">类别<select name="category" className={field}><option value="chair">椅子</option><option value="desk">桌子</option><option value="computer">电脑</option><option value="bicycle">自行车</option><option value="appliance">家电</option><option value="other">其他</option></select></label>
        <label className="block text-sm">卖家描述成色<select name="condition" defaultValue="unknown" className={field}><option value="unknown">未说明</option><option value="new">全新</option><option value="like_new">近新</option><option value="good">良好</option><option value="fair">一般</option></select></label>
        <label className="block text-sm">广告报价（新币，可留空）<input min={0} step="0.01" type="number" name="asking_price_sgd" className={field} /></label>
        <label className="block text-sm">报价范围<select name="price_basis" defaultValue="unknown" className={field}><option value="unknown">尚不清楚</option><option value="item">每件</option><option value="bundle">整组</option></select></label>
        <label className="block text-sm">广告数量（可留空）<input min={1} max={10000} type="number" name="offered_quantity" className={field} /></label>
        <label className="block text-sm">来源标注取货地点<input maxLength={240} name="collection_area" className={field} /></label>
      </div>
      <label className="block text-sm">来源链接（可留空）<input type="url" name="source_url" className={field} /></label>
      <label className="block text-sm">来源原话<textarea required maxLength={6000} name="source_quote" className={field} /></label>
      <button disabled={busy} className="rounded-lg bg-primary px-4 py-2 text-primary-foreground disabled:opacity-50">{busy ? "正在导入…" : "导入私有商品库"}</button>
    </form>{notice && <p role="status" className="text-sm">{notice}</p>}
  </section>;
}
