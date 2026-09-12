import type { Metadata } from "next";
import { AdminBoundary } from "@/components/admin/admin-boundary";
import { AdminOverview } from "@/components/admin/admin-overview";
import { PageHeader } from "@/components/page-header";

export const metadata: Metadata = { title: "Super Agent administration" };

export default function AdminPage() {
  return <AdminBoundary><div className="mx-auto w-full max-w-6xl pb-12"><PageHeader eyebrow="Administrator" title="Operations overview" description="Manage acquisition, the core listing database, publication, and AI models from one protected workspace." /><AdminOverview /></div></AdminBoundary>;
}
