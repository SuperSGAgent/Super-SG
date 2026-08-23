import type { Metadata } from "next";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { PageHeader } from "@/components/page-header";
export const metadata: Metadata = { title: "Settings" };
export default function SettingsPage() { return <><PageHeader eyebrow="Workspace" title="Settings" description="Preview the shared form controls used across the product." /><Card><CardHeader><CardTitle>Profile preview</CardTitle><CardDescription>These controls are local examples and are not saved.</CardDescription></CardHeader><CardContent className="max-w-lg space-y-5"><Input label="Display name" name="display-name" placeholder="How should we address you?" hint="This value stays in your browser and is not submitted." /><Input label="Email" name="email" type="email" defaultValue="preview@example.com" disabled hint="Disabled input example" /><Button disabled>Save settings</Button></CardContent></Card></>; }
