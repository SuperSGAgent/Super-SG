import type { Metadata } from "next";
import { AdminBoundary } from "@/components/admin/admin-boundary";
import { AdminModels } from "@/components/admin/admin-models";
import { PageHeader } from "@/components/page-header";

export const metadata: Metadata = { title: "AI model administration" };

export default function AdminModelsPage() {
  return <AdminBoundary><div className="mx-auto w-full max-w-6xl pb-12"><PageHeader eyebrow="Administrator" title="AI models" description="Manage the server-side model profiles used by renter and owner conversations." /><AdminModels /></div></AdminBoundary>;
}
