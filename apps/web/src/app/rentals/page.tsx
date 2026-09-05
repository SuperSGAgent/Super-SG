import type { Metadata } from "next";
import { SuperConcierge } from "@/components/super-concierge";

export const metadata: Metadata = { title: "Rentals" };

export default function RentalsPage() {
  return <SuperConcierge />;
}
