"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Bot, Clock3, Home, LoaderCircle, Upload } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { activateUserTask } from "@/lib/task-cache";
import { listUserTasks, UserTaskApiError, type UserTask } from "@/lib/user-task-api";
import { useAuth } from "@/components/auth-provider";

export function TaskHistory() {
  const router = useRouter();
  const auth = useAuth();
  const [tasks, setTasks] = useState<UserTask[] | null>(null);
  const [error, setError] = useState<Error | null>(null);

  async function load() {
    setError(null);
    try { setTasks(await listUserTasks()); }
    catch (cause) { setError(cause instanceof Error ? cause : new Error("Task history could not load.")); }
  }

  useEffect(() => {
    if (auth.loading || auth.isGuest) return;
    let active = true;
    void listUserTasks()
      .then((items) => { if (active) setTasks(items); })
      .catch((cause) => { if (active) setError(cause instanceof Error ? cause : new Error("Task history could not load.")); });
    return () => { active = false; };
  }, [auth.isGuest, auth.loading]);

  if (!auth.loading && auth.isGuest) return <Card><CardHeader><CardTitle>Sign in to keep your task history</CardTitle><CardDescription>Guest conversations are temporary on this device. Use “Guest · Sign in” above to create an account and carry your current task into your saved history.</CardDescription></CardHeader><CardContent><Button onClick={() => router.push("/rentals")}><Bot />Continue as Guest</Button></CardContent></Card>;

  function resume(task: UserTask) {
    if (task.taskType === "journey" || task.taskType === "secondhand") {
      const path = task.taskType === "journey" ? "/travel" : "/secondhand";
      router.push(`${path}?task=${encodeURIComponent(task.id)}`);
      return;
    }
    activateUserTask(task);
    router.push(task.taskType === "find_home" ? "/rentals" : "/rentals/list-property");
  }

  if (!tasks && !error) return <div className="flex min-h-48 items-center justify-center gap-2 text-sm text-muted-foreground"><LoaderCircle className="size-4 animate-spin" />Loading task history…</div>;
  if (error) {
    const unauthorized = error instanceof UserTaskApiError && error.isUnauthorized;
    return <Card><CardHeader><CardTitle>{unauthorized ? "Sign in to view task history" : "Task history could not load"}</CardTitle><CardDescription>{error.message}</CardDescription></CardHeader><CardContent><Button variant="outline" onClick={() => void load()}>Try again</Button></CardContent></Card>;
  }
  if (!tasks?.length) return <Card><CardHeader><CardTitle>No tasks yet</CardTitle><CardDescription>Start a conversation with Super. Your messages, confirmed requirements and progress will appear here.</CardDescription></CardHeader><CardContent><Button onClick={() => router.push("/rentals")}><Bot />Talk to Super</Button></CardContent></Card>;

  return <div className="grid gap-4">{tasks.map((task) => {
    const Icon = task.taskType === "find_home" ? Home : Upload;
    const statusLabel = task.status === "active" ? "In progress" : task.status === "completed" ? "Completed" : "Archived";
    return <Card key={task.id}><CardHeader className="flex-row items-start justify-between gap-4"><div><CardTitle className="flex items-center gap-2 text-base"><Icon className="size-4 text-primary" />{task.title}</CardTitle><CardDescription className="mt-2 flex items-center gap-2"><Clock3 className="size-3" />Updated {new Date(task.lastActivityAt).toLocaleString()} · {statusLabel}</CardDescription></div><Button variant="outline" onClick={() => resume(task)}>Resume</Button></CardHeader></Card>;
  })}</div>;
}
