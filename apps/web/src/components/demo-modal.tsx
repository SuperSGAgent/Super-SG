"use client";

import { useState } from "react";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";

export function DemoModal() {
  const [open, setOpen] = useState(false);
  return <><Button variant="secondary" size="lg" onClick={() => setOpen(true)}>Preview controls <ArrowRight aria-hidden="true" /></Button><Modal open={open} onOpenChange={setOpen} title="Shared component preview" description="Try the keyboard and focus behavior. Nothing entered here is submitted or saved."><div className="space-y-5"><Input label="Preferred neighbourhood" name="modal-neighbourhood" placeholder="For example, Tiong Bahru" hint="Demo input only" /><div className="flex justify-end"><Button variant="outline" onClick={() => setOpen(false)}>Done</Button></div></div></Modal></>;
}
