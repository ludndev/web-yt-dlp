"use client";

import { useEffect, useState } from "react";

import { DownloadForm } from "@/components/DownloadForm";
import { TaskCard } from "@/components/TaskCard";
import { ApiError, clearApiKey, getConfig, setApiKey } from "@/lib/api";

const STORAGE_KEY = "web-yt-dlp:tasks";

interface StoredTask {
  taskId: string;
  url: string;
  preview?: any;
}

export default function Home() {
  const [telegramEnabled, setTelegramEnabled] = useState(false);
  const [tasks, setTasks] = useState<StoredTask[]>([]);
  const [loadingConfig, setLoadingConfig] = useState(true);
  const [authRequired, setAuthRequired] = useState(false);
  const [password, setPassword] = useState("");
  const [authError, setAuthError] = useState("");

  useEffect(() => {
    try {
      const stored = localStorage.getItem(STORAGE_KEY);
      if (stored) setTasks(JSON.parse(stored));
    } catch {
      // Ignore malformed/unavailable local storage.
    }

    loadConfig();
  }, []);

  async function loadConfig() {
    setLoadingConfig(true);
    setAuthError("");

    try {
      const cfg = await getConfig();
      setTelegramEnabled(cfg.telegram_enabled);
      setAuthRequired(false);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        clearApiKey();
        setAuthRequired(true);
      } else {
        setTelegramEnabled(false);
        setAuthRequired(false);
      }
    } finally {
      setLoadingConfig(false);
    }
  }

  async function handlePasswordSubmit(e: React.FormEvent) {
    e.preventDefault();
    setAuthError("");

    const nextPassword = password.trim();
    setApiKey(nextPassword);

    try {
      const cfg = await getConfig();
      setTelegramEnabled(cfg.telegram_enabled);
      setAuthRequired(false);
      setPassword("");
    } catch (err) {
      clearApiKey();
      if (err instanceof ApiError && err.status === 401) {
        setAuthError("Incorrect password.");
      } else {
        setAuthError("Failed to verify access.");
      }
      setAuthRequired(true);
    }
  }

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

      {loadingConfig ? (
        <section className="rounded-2xl border border-border bg-card p-6 text-sm text-muted-foreground shadow-sm">
          Loading configuration...
        </section>
      ) : authRequired ? (
        <section className="rounded-2xl border border-border bg-card p-6 shadow-sm">
          <form onSubmit={handlePasswordSubmit} className="flex flex-col gap-4">
            <div className="flex flex-col gap-1">
              <h2 className="text-lg font-medium">Password required</h2>
              <p className="text-sm text-muted-foreground">
                Enter the API password to unlock the web interface.
              </p>
            </div>

            <div className="flex flex-col gap-2 sm:flex-row">
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Password"
                className="flex-1 rounded-md border border-input bg-background px-3 py-2 text-sm outline-none ring-offset-background placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
                autoComplete="current-password"
              />
              <button
                type="submit"
                className="inline-flex items-center justify-center rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground"
              >
                Unlock
              </button>
            </div>

            {authError && <p className="text-sm text-destructive">{authError}</p>}
          </form>
        </section>
      ) : (
        <DownloadForm telegramEnabled={telegramEnabled} onTaskCreated={addTask} />
      )}

      {!authRequired && !loadingConfig && tasks.length > 0 && (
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
