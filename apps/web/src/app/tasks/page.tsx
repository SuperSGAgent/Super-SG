import type { Metadata } from "next";
import { PageHeader } from "@/components/page-header";
import { TaskHistory } from "@/components/task-history";

export const metadata: Metadata = { title: "Task history" };

export default function TasksPage() {
  return <><PageHeader eyebrow="Rental workspace" title="Task history" description="Resume previous conversations and keep track of every rental journey." /><TaskHistory /></>;
}
