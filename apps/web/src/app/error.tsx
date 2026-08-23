"use client";
import { ErrorState } from "@/components/ui/state-display";
export default function ErrorPage({ reset }: { error: Error & { digest?: string }; reset: () => void }) { return <ErrorState title="This page could not be displayed" description="Something unexpected happened. Your information is safe." actionLabel="Try again" onAction={reset} />; }
