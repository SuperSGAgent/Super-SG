import type { Metadata } from "next";
import { ListingResults } from "@/components/listing-results";

export const metadata: Metadata = { title: "Listing results" };

export default function ResultsPage() {
  return <ListingResults />;
}
