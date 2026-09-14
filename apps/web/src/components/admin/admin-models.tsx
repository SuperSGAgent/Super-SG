"use client";

import { useState } from "react";
import { AdminLLMProfiles } from "@/components/admin/acquisition/admin-llm-profiles";
import { AgentReleaseControl } from "@/components/admin/agent-release-control";

export function AdminModels() {
  const [error, setError] = useState<string | null>(null);
  return <div className="space-y-10">{error && <p role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">{error}</p>}<AdminLLMProfiles onError={setError} /><AgentReleaseControl /></div>;
}
