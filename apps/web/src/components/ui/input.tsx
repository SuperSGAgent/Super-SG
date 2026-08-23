import * as React from "react";
import { cn } from "@/lib/utils";

type InputProps = React.ComponentProps<"input"> & { label: string; hint?: string; error?: string };
export function Input({ label, hint, error, id, className, ...props }: InputProps) {
  const generatedId = React.useId();
  const inputId = id ?? generatedId;
  const helpId = `${inputId}-help`;
  return <div className="space-y-1.5"><label htmlFor={inputId} className="block text-sm font-medium">{label}</label><input id={inputId} aria-invalid={Boolean(error)} aria-describedby={hint || error ? helpId : undefined} className={cn("h-10 w-full rounded-lg border border-input bg-background px-3 text-sm shadow-soft transition-colors placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/25 disabled:cursor-not-allowed disabled:bg-muted disabled:opacity-70 aria-invalid:border-destructive", className)} {...props} />{(error || hint) && <p id={helpId} className={cn("text-xs", error ? "text-destructive" : "text-muted-foreground")}>{error ?? hint}</p>}</div>;
}
