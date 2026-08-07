"use client";

import { useEffect, useState } from "react";

import { DownloadForm } from "@/components/DownloadForm";
import { TaskCard } from "@/components/TaskCard";
import { getConfig } from "@/lib/api";

const STORAGE_KEY = "web-yt-dlp:tasks";

interface StoredTask {
  taskId: string;
  url: string;
  preview?: any;
}

export default function Home() {
  const [telegramEnabled, setTelegramEnabled] = useState(false);
  const [tasks, setTasks] = useState<StoredTask[]>([]);

  useEffect(() => {
    getConfig()
      .then((cfg) => setTelegramEnabled(cfg.telegram_enabled))
      .catch(() => setTelegramEnabled(false));

    try {
      const stored = localStorage.getItem(STORAGE_KEY);
      if (stored) setTasks(JSON.parse(stored));
    } catch {
      // Ignore malformed/unavailable local storage.
    }
  }, []);

  function addTask(taskId: string, url: string, preview?: any) {
    setTasks((prev) => {
      const next = [{ taskId, url, preview }, ...prev].slice(0, 20);
      try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
      } catch {
        // Ignore storage quota/availability errors.
      }
      return next;
    });
  }

  return (
    <main className="mx-auto flex max-w-2xl flex-col gap-8 px-4 py-16">
      <div className="flex flex-col gap-2">
        <h1 className="text-2xl font-semibold tracking-tight">web-yt-dlp</h1>
        <p className="text-muted-foreground">
          Paste a video URL to download it and archive it to object storage.
        </p>
      </div>

      <DownloadForm telegramEnabled={telegramEnabled} onTaskCreated={addTask} />

      {tasks.length > 0 && (
        <div className="flex flex-col gap-3">
          {tasks.map((task) => (
            <TaskCard
              key={task.taskId}
              taskId={task.taskId}
              url={task.url}
              preview={task.preview}
            />
          ))}
        </div>
      )}
    </main>
  );
}
