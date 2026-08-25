import type { Metadata } from "next";
import { PageHeader } from "@/components/page-header";
import { SavedListings } from "@/components/saved/saved-listings";
export const metadata: Metadata = { title: "Saved" };
export default function SavedPage() { return <><PageHeader eyebrow="Workspace" title="Saved" description="Rentals saved to your authenticated shortlist." /><SavedListings /></>; }
