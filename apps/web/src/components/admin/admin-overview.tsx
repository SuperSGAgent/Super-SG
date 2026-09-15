import Link from "next/link";
import { Activity, ArrowRight, Cpu, Database, ShieldCheck, Waypoints } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

const areas = [
  {
    title: "Acquisition",
    description: "Manage collection sources and jobs, then review immutable source evidence before promotion.",
    href: "/admin/acquisition",
    label: "Open acquisition",
    icon: Waypoints,
  },
  {
    title: "Listing database",
    description: "Inspect, edit with version history, manage lifecycle states, or safely delete core listings from one inventory view.",
    href: "/admin/listings",
    label: "Open listing database",
    icon: Database,
  },
  {
    title: "Workflow runs",
    description: "Inspect durable tool execution, retries and stale results, and cancel queued work without touching conversation facts.",
    href: "/admin/workflows",
    label: "Open workflow runs",
    icon: Activity,
  },
  {
    title: "AI models",
    description: "Configure and activate server-side model profiles without exposing provider secrets in the browser.",
    href: "/admin/models",
    label: "Open AI models",
    icon: Cpu,
  },
  {
    title: "Quality & governance",
    description: "Inspect data quality, usage and privacy-safe run evidence; control model budgets and emergency provider switches.",
    href: "/admin/governance",
    label: "Open governance",
    icon: ShieldCheck,
  },
] as const;

export function AdminOverview() {
  return <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
    {areas.map(({ title, description, href, label, icon: Icon }) => <Card key={href} className="flex min-w-0 flex-col overflow-hidden">
      <CardHeader><div className="mb-3 grid size-10 place-items-center rounded-xl bg-primary/10 text-primary"><Icon className="size-5" aria-hidden="true" /></div><CardTitle>{title}</CardTitle></CardHeader>
      <CardContent className="flex flex-1 flex-col gap-5"><p className="flex-1 text-sm leading-6 text-muted-foreground">{description}</p><Link href={href} className="inline-flex items-center gap-2 self-start rounded-lg font-medium text-primary hover:underline focus-visible:outline-2">{label}<ArrowRight className="size-4" aria-hidden="true" /></Link></CardContent>
    </Card>)}
  </div>;
}
