import type { Metadata } from "next";
import { AcquisitionWorkspace } from "@/components/admin/acquisition/acquisition-workspace";

export const metadata: Metadata = { title: "Listing acquisition administration" };

export default function AcquisitionAdminPage() {
  return <AcquisitionWorkspace />;
}
