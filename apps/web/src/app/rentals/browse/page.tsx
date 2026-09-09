import type { Metadata } from "next";
import { BrowseListings } from "@/components/browse-listings";

export const metadata: Metadata = { title: "Browse rental listings" };

export default function BrowseListingsPage() {
  return <BrowseListings />;
}
