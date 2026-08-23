"use client";

import * as React from "react";
import { X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

type ModalProps = { open: boolean; onOpenChange: (open: boolean) => void; title: string; description?: string; children: React.ReactNode; className?: string };

export function Modal({ open, onOpenChange, title, description, children, className }: ModalProps) {
  const ref = React.useRef<HTMLDialogElement>(null);
  const titleId = React.useId();
  const descriptionId = React.useId();
  React.useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);
  return <dialog ref={ref} aria-labelledby={titleId} aria-describedby={description ? descriptionId : undefined} onClose={() => onOpenChange(false)} onCancel={() => onOpenChange(false)} onClick={(event) => { if (event.target === ref.current) onOpenChange(false); }} className={cn("m-auto w-[calc(100%-2rem)] max-w-lg rounded-2xl border bg-card p-0 text-card-foreground shadow-raised backdrop:bg-foreground/35 backdrop:backdrop-blur-[2px]", className)}>
    <div className="flex items-start justify-between gap-4 border-b p-5"><div><h2 id={titleId} className="text-lg font-semibold">{title}</h2>{description && <p id={descriptionId} className="mt-1 text-sm leading-6 text-muted-foreground">{description}</p>}</div><Button variant="ghost" size="icon" aria-label="Close dialog" onClick={() => onOpenChange(false)}><X aria-hidden="true" /></Button></div>
    <div className="p-5">{children}</div>
  </dialog>;
}
