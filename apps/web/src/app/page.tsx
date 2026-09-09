import Link from "next/link";
import { ArrowRight, Bot, Search, Upload } from "lucide-react";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { PageHeader } from "@/components/page-header";

const userJourneys = [
  {
    title: "Talk to Super",
    text: "Tell Super whether you want to find a home or publish a property. It routes you into the complete conversational flow and keeps your opening message.",
    href: "/rentals",
    action: "Open concierge",
    icon: Bot,
  },
  {
    title: "Browse rental listings",
    text: "Manually browse published inventory with real listing media, then open the intelligent matching flow when you want tailored recommendations.",
    href: "/rentals/browse",
    action: "Browse listings",
    icon: Search,
  },
  {
    title: "List a property",
    text: "Use conversation, voice, images, and video to provide property details and confirm the normalized listing before it is saved.",
    href: "/rentals/list-property",
    action: "Publish a property",
    icon: Upload,
  },
] as const;

export default function HomePage() {
  return <>
    <PageHeader eyebrow="Rental workspace" title="How can Super help today?" description="Use the full conversational concierge, browse published homes manually, or list your own property." />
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
