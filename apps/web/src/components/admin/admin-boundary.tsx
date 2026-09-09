"use client";

import { hasAcquisitionPermission } from "@/lib/admin-auth";

export function AdminBoundary({ children }: { children: React.ReactNode }) {
  if (!hasAcquisitionPermission()) {
    return <section role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-6"><h1 className="text-xl font-semibold">Administrator access required</h1><p className="mt-2 text-sm text-muted-foreground">This workspace requires an authenticated administrator session. The API independently validates every operation.</p></section>;
  }
  return children;
}
