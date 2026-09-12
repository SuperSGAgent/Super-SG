import type { Metadata } from "next";
import { AdminBoundary } from "@/components/admin/admin-boundary";
import { AdminListings } from "@/components/admin/admin-listings";
import { PageHeader } from "@/components/page-header";

export const metadata: Metadata = { title: "Listing database administration" };

export default function AdminListingsPage() {
  return <AdminBoundary><div className="mx-auto w-full max-w-6xl pb-12"><PageHeader eyebrow="Administrator" title="Listing database" description="Inspect, version, manage lifecycle states, and safely remove canonical records. Every edit is audited; publication remains an explicit administrator action." /><AdminListings /></div></AdminBoundary>;
}
