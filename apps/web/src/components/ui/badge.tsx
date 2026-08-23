import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva("inline-flex w-fit items-center rounded-full border px-2.5 py-1 text-xs font-medium", { variants: { variant: { default: "border-transparent bg-secondary text-secondary-foreground", outline: "border-border bg-background text-muted-foreground", success: "border-transparent bg-emerald-100 text-emerald-800", inverse: "border-white/20 bg-white/10 text-white" } }, defaultVariants: { variant: "default" } });
export function Badge({ className, variant, ...props }: React.ComponentProps<"span"> & VariantProps<typeof badgeVariants>) { return <span className={cn(badgeVariants({ variant }), className)} {...props} />; }
export { badgeVariants };
