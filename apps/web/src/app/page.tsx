import Link from "next/link";
import { ArrowRight, Building2, MessageSquareText } from "lucide-react";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { PageHeader } from "@/components/page-header";

const userJourneys = [
  {
    title: "Find a rental",
    text: "Browse published homes, describe your requirements, and compare deterministic matches from the live listing inventory.",
    href: "/rentals",
    action: "Search rentals",
    icon: Building2,
  },
  {
    title: "Add a listing by conversation",
    text: "Share property details naturally. The assistant asks for missing facts, shows a confirmation summary, and saves only after approval.",
    href: "/listings/new",
    action: "Start a conversation",
    icon: MessageSquareText,
  },
] as const;

export default function HomePage() {
  return <>
    <PageHeader eyebrow="Rental workspace" title="How can we help today?" description="Search the published rental inventory or add a property through the conversational intake flow." />
    <section aria-label="Rental services" className="page-grid">
      {userJourneys.map(({ title, text, href, action, icon: Icon }) => <Card key={href} className="flex min-h-64 flex-col">
        <CardHeader className="flex-row items-start gap-4">
          <span className="rounded-xl bg-accent p-3 text-accent-foreground"><Icon aria-hidden="true" className="size-5" /></span>
          <div><CardTitle>{title}</CardTitle><CardDescription className="mt-2 leading-6">{text}</CardDescription></div>
        </CardHeader>
        <CardContent className="mt-auto">
          <Link href={href} className={buttonVariants({ size: "lg" })}>{action}<ArrowRight aria-hidden="true" /></Link>
        </CardContent>
      </Card>)}
    </section>
  </>;
}
