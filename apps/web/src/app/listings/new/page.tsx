import type { Metadata } from "next";
import { redirect } from "next/navigation";

export const metadata: Metadata = { title: "Add a rental listing" };

export default function NewListingPage(): never {
  redirect("/rentals/list-property");
}
