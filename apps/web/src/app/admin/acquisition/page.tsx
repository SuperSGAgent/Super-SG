import type { Metadata } from "next";
import { AcquisitionWorkspace } from "@/components/admin/acquisition/acquisition-workspace";
import { AdminBoundary } from "@/components/admin/admin-boundary";

export const metadata: Metadata = { title: "Listing acquisition administration" };

export default function AcquisitionAdminPage() {
  return <AdminBoundary><AcquisitionWorkspace /></AdminBoundary>;
}
