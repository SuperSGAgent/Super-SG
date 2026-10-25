import type { Metadata } from "next";
import type { ReactNode } from "react";
import { AppShell } from "@/components/app-shell";
import { AuthProvider } from "@/components/auth-provider";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Super Agent", template: "%s | Super Agent" },
  description: "A clear workspace for your rental journey.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className="h-full bg-background antialiased">
      <body className="min-h-dvh w-full min-w-0"><AuthProvider><AppShell>{children}</AppShell></AuthProvider></body>
    </html>
  );
}
