import type { Metadata } from "next";
import { RentalIntake } from "@/components/rental-intake";

export const metadata: Metadata = { title: "Rentals" };

export default function RentalsPage() {
  return <RentalIntake />;
}
