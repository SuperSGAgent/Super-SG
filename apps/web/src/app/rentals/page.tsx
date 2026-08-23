import type { Metadata } from "next";
import { Search } from "lucide-react";
import { EmptyState } from "@/components/ui/state-display";
import { PageHeader } from "@/components/page-header";
export const metadata: Metadata = { title: "Rentals" };
export default function RentalsPage() { return <><PageHeader eyebrow="Workspace" title="Rentals" description="Rental discovery will live here once the search experience is ready." /><EmptyState icon={Search} title="No rental search yet" description="This page is an intentional placeholder. It does not display or request real inventory." /></>; }
