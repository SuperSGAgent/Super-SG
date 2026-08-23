import type { LucideIcon } from "lucide-react";
import { AlertCircle, LoaderCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

type EmptyStateProps = { icon: LucideIcon; title: string; description: string };
export function EmptyState({ icon: Icon, title, description }: EmptyStateProps) { return <Card className="grid min-h-72 place-items-center border-dashed"><div className="max-w-md p-8 text-center"><span className="mx-auto grid size-12 place-items-center rounded-2xl bg-muted text-muted-foreground"><Icon aria-hidden="true" className="size-5" /></span><h2 className="mt-4 font-semibold">{title}</h2><p className="mt-2 text-sm leading-6 text-muted-foreground">{description}</p></div></Card>; }

export function LoadingState({ label = "Loading" }: { label?: string }) { return <div role="status" aria-live="polite" className="grid min-h-72 place-items-center"><div className="text-center"><LoaderCircle aria-hidden="true" className="mx-auto size-6 animate-spin text-primary motion-reduce:animate-none" /><p className="mt-3 text-sm text-muted-foreground">{label}</p></div></div>; }

type ErrorStateProps = { title: string; description: string; actionLabel: string; onAction: () => void };
export function ErrorState({ title, description, actionLabel, onAction }: ErrorStateProps) { return <div role="alert" className="grid min-h-72 place-items-center"><Card className="max-w-md p-7 text-center"><AlertCircle aria-hidden="true" className="mx-auto size-7 text-destructive" /><h2 className="mt-4 font-semibold">{title}</h2><p className="mt-2 text-sm leading-6 text-muted-foreground">{description}</p><Button className="mt-5" onClick={onAction}>{actionLabel}</Button></Card></div>; }
