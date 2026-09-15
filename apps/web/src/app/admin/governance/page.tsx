import { PageHeader } from "@/components/page-header";
import { AdminBoundary } from "@/components/admin/admin-boundary";
import { AdminGovernance } from "@/components/admin/admin-governance";

export default function AdminGovernancePage() {
  return <AdminBoundary><div className="mx-auto w-full max-w-6xl pb-12"><PageHeader eyebrow="Administrator" title="Quality & governance" description="Monitor data quality, budgets, emergency controls, privacy-bounded runs and immutable release evidence." /><AdminGovernance /></div></AdminBoundary>;
}
