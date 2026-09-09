import type { Metadata } from "next";
import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { ListingConversation } from "@/components/listing-conversation";
import { PageHeader } from "@/components/page-header";

export const metadata: Metadata = { title: "Add a rental listing" };

export default function NewListingPage() {
  return <div className="space-y-5">
    <PageHeader eyebrow="Listing intake" title="Add a rental by conversation" description="Provide the details you know. The assistant will request important missing facts and ask for confirmation before saving." />
    <ListingConversation />
    <Link href="/rentals" className="inline-flex items-center gap-1.5 text-sm font-medium text-primary hover:underline focus-visible:outline-2 focus-visible:outline-offset-2"><ArrowLeft aria-hidden="true" className="size-3.5" />Return to rental search</Link>
  </div>;
}
