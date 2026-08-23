import type { Metadata } from "next";
import { Heart } from "lucide-react";
import { EmptyState } from "@/components/ui/state-display";
import { PageHeader } from "@/components/page-header";
export const metadata: Metadata = { title: "Saved" };
export default function SavedPage() { return <><PageHeader eyebrow="Workspace" title="Saved" description="A future home for rentals you want to revisit." /><EmptyState icon={Heart} title="Nothing saved" description="Saving rentals is not available in this foundation preview." /></>; }
