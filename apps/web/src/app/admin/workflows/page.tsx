import type { Metadata } from "next";
import { AdminBoundary } from "@/components/admin/admin-boundary";
import { AdminWorkflows } from "@/components/admin/admin-workflows";
import { PageHeader } from "@/components/page-header";

export const metadata: Metadata = { title: "Workflow administration" };

export default function AdminWorkflowsPage() {
  return <AdminBoundary><div className="mx-auto w-full max-w-6xl pb-12"><PageHeader eyebrow="Administrator" title="Workflow runs" description="Monitor durable rental workflow tools, bounded retries and stale-result protection." /><AdminWorkflows /></div></AdminBoundary>;
}
