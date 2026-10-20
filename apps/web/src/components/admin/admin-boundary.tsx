"use client";

import { hasAdminPermission } from "@/lib/admin-auth";
import { useAuth } from "@/components/auth-provider";
import { AccountMenu } from "@/components/account-menu";
import Link from "next/link";

export function AdminBoundary({ children }: { children: React.ReactNode }) {
  const auth = useAuth();
  if (!hasAdminPermission(auth.permissions)) {
    return <section role="alert" className="m-4 space-y-4 rounded-lg border border-destructive/30 bg-destructive/5 p-6"><h1 className="text-xl font-semibold">Administrator access required</h1><p className="text-sm text-muted-foreground">Sign in with an authorized administrator account. The API independently validates every operation.</p><AccountMenu /><Link className="block text-sm underline" href="/rentals">Return to user workspace</Link></section>;
  }
  return children;
}
