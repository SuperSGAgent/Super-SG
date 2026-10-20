import type { RecommendationExperience } from "@/lib/search-api";

export function SelectionAdvicePanel({ advice }: { advice: RecommendationExperience["selection_advice"] }) {
  if (!advice) return null;
  return <div role="status" aria-label="顾问选择建议" className="rounded-lg border bg-muted/40 p-3 text-sm">
    <p className="font-medium">{advice.status === "recommended" ? "有依据的首选建议" : "暂不指定首选"}</p>
    <p>{advice.summary}</p>
  </div>;
}
