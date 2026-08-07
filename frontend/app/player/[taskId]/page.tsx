"use client";

import { useParams, useSearchParams } from "next/navigation";

import { VideoPlayer } from "@/components/VideoPlayer";

export default function PlayerPage() {
  const params = useParams<{ taskId: string }>();
  const searchParams = useSearchParams();
  const taskId = params?.taskId;
  const title = searchParams.get("title") || "Video player";
  const poster = searchParams.get("poster") || undefined;

  if (!taskId) {
    return <p className="text-sm text-destructive">Missing task id.</p>;
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-5xl flex-col gap-6 px-4 py-8">
      <header className="flex flex-col gap-2">
        <h1 className="truncate text-2xl font-semibold tracking-tight">{title}</h1>
        <p className="text-sm text-muted-foreground">Task {taskId}</p>
      </header>

      <section className="overflow-hidden rounded-2xl border border-border bg-card shadow-sm">
        <VideoPlayer taskId={taskId} poster={poster} />
      </section>
    </main>
  );
}