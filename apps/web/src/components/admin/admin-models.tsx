"use client";

import { useState } from "react";
import { AdminLLMProfiles } from "@/components/admin/acquisition/admin-llm-profiles";

export function AdminModels() {
  const [error, setError] = useState<string | null>(null);
  return <>{error && <p role="alert" className="mb-4 rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">{error}</p>}<AdminLLMProfiles onError={setError} /></>;
}
