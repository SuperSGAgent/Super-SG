import { ArrowRight, Compass, Sparkles } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { DemoModal } from "@/components/demo-modal";
import { PageHeader } from "@/components/page-header";

const previewSteps = [
  { title: "Describe what matters", text: "Future rental preferences will begin here.", icon: Compass },
  { title: "Review with confidence", text: "Shortlists and comparisons will have a clear home.", icon: Sparkles },
] as const;

export default function HomePage() {
  return <>
    <PageHeader eyebrow="Home" title="Good morning" description="Your calm starting point for finding a place to call home." />
    <Card className="overflow-hidden border-primary/15 bg-primary text-primary-foreground">
      <CardContent className="grid gap-8 p-6 sm:p-8 lg:grid-cols-[1fr_auto] lg:items-end">
        <div className="max-w-2xl"><Badge variant="inverse">Foundation preview</Badge><h2 className="mt-4 text-2xl font-semibold tracking-tight sm:text-3xl">A simpler rental search is taking shape.</h2><p className="mt-3 max-w-xl text-sm leading-6 text-primary-foreground/75">This workspace is demo-only. Search, recommendations, and real inventory will arrive in later product stages.</p></div>
        <DemoModal />
      </CardContent>
    </Card>
    <section className="mt-6" aria-labelledby="next-heading">
      <div className="mb-4 flex items-center justify-between gap-4"><h2 id="next-heading" className="text-lg font-semibold">What belongs here</h2><Badge variant="outline">Preview only</Badge></div>
      <div className="page-grid">{previewSteps.map(({ title, text, icon: Icon }) => <Card key={title}><CardHeader className="flex-row items-start gap-4"><span className="rounded-xl bg-accent p-3 text-accent-foreground"><Icon aria-hidden="true" className="size-5" /></span><div><CardTitle>{title}</CardTitle><CardDescription>{text}</CardDescription></div></CardHeader><CardContent><Button variant="ghost" disabled>Coming later <ArrowRight aria-hidden="true" /></Button></CardContent></Card>)}</div>
    </section>
  </>;
}
