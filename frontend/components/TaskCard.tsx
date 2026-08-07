"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { AlertCircle, CheckCircle2, ExternalLink, Loader2, Play } from "lucide-react";
import { fetchEventSource } from "@microsoft/fetch-event-source";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { buildAuthHeaders, streamUrl, type TaskStatus } from "@/lib/api";

const STATUS_LABELS: Record<TaskStatus["status"], string> = {
  pending: "Queued",
  downloading: "Downloading",
  uploading: "Uploading",
  done: "Done",
  failed: "Failed",
};

interface TaskCardProps {
  taskId: string;
  url: string;
  preview?: any;
}

// EventSource reconnects automatically on a transient network blip -
// unless the caller calls close(), which permanently gives up. A single
// `onerror` firing doesn't distinguish "the browser will retry this in a
// second" from "this connection is truly dead", so closing on the very
// first error would turn every brief hiccup (a backend redeploy, a proxy
// blip) into a card stuck at its last known percent forever. Only give up
// after several consecutive errors with no successful message between
// them.
const MAX_CONSECUTIVE_ERRORS = 5;

export function TaskCard({ taskId, url, preview }: TaskCardProps) {
  const [task, setTask] = useState<TaskStatus | null>(null);
  const [connectionError, setConnectionError] = useState(false);

  useEffect(() => {
    const abortController = new AbortController();
    let consecutiveErrors = 0;

    fetchEventSource(streamUrl(taskId), {
      signal: abortController.signal,
      headers: buildAuthHeaders(),
      onopen: async (response) => {
        if (response.status === 401) {
          setConnectionError(true);
          abortController.abort();
          throw new Error("Unauthorized");
        }
        if (!response.ok) {
          throw new Error(`Unexpected response status ${response.status}`);
        }
      },
      onmessage(event) {
        consecutiveErrors = 0;
        setConnectionError(false);
        const data = JSON.parse(event.data) as TaskStatus & { error?: string };
        setTask(data as TaskStatus);
        if (data.status === "done" || data.status === "failed") {
          abortController.abort();
        }
      },
      onerror() {
        consecutiveErrors += 1;
        if (consecutiveErrors >= MAX_CONSECUTIVE_ERRORS) {
          setConnectionError(true);
          abortController.abort();
        }
      },
    }).catch(() => {
      // Connection errors are surfaced through the existing state.
    });

    return () => {
      abortController.abort();
    };
  }, [taskId]);

  const status = task?.status ?? "pending";
  const percent = task?.percent ?? 0;
  const isTerminal = status === "done" || status === "failed";

  function formatDuration(seconds?: number | null) {
    if (!seconds && seconds !== 0) return "";
    const s = Number(seconds) || 0;
    const hrs = Math.floor(s / 3600);
    const mins = Math.floor((s % 3600) / 60);
    const secs = Math.floor(s % 60);
    if (hrs > 0) return `${hrs}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
    return `${mins}:${String(secs).padStart(2, "0")}`;
  }

  function formatBytes(bytes?: number | null) {
    if (bytes == null) return "";
    const units = ["B", "KB", "MB", "GB", "TB"];
    let value = Number(bytes);
    let unitIndex = 0;

    while (value >= 1024 && unitIndex < units.length - 1) {
      value /= 1024;
      unitIndex += 1;
    }

    return `${value >= 10 || unitIndex === 0 ? value.toFixed(0) : value.toFixed(1)} ${units[unitIndex]}`;
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center justify-between gap-2 text-base">
          <div className="flex items-center gap-3 truncate">
            {preview?.thumbnail ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={preview.thumbnail}
                alt={preview.title || "thumbnail"}
                className="h-12 w-20 flex-shrink-0 rounded object-cover"
              />
            ) : (
              <div className="h-12 w-20 flex-shrink-0 rounded bg-muted" />
            )}

            <div className="min-w-0">
              <div className="truncate font-medium" title={preview?.title || url}>
                {preview?.title || url}
              </div>
              {preview?.channel && (
                <div className="text-sm text-muted-foreground truncate">{preview.channel}</div>
              )}
              {preview?.estimated_size != null && (
                <div className="text-xs text-muted-foreground">
                  Estimated size: {formatBytes(preview.estimated_size)}
                </div>
              )}
            </div>
          </div>

          <div className="flex items-start gap-2">
            {preview?.duration != null && (
              <div className="text-sm text-muted-foreground">{formatDuration(preview.duration)}</div>
            )}
            <StatusIcon status={status} />
          </div>
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <Progress value={isTerminal ? 100 : percent} />

        <div className="flex items-center justify-between text-sm text-muted-foreground">
          <span>{STATUS_LABELS[status]}</span>
          <span>
            {status === "downloading" && task
              ? [task.speed, task.eta ? `ETA ${task.eta}` : ""].filter(Boolean).join(" · ")
              : `${percent}%`}
          </span>
        </div>

        {connectionError && !isTerminal && (
          <p className="text-sm text-destructive">Lost connection to the server.</p>
        )}

        {status === "failed" && task?.error && (
          <p className="text-sm text-destructive">{task.error}</p>
        )}

        {status === "done" && task?.download_url && (
          <div className="flex flex-wrap items-center gap-3">
            <a
              href={task.download_url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-sm font-medium text-primary underline underline-offset-4"
            >
              Download file <ExternalLink className="h-3.5 w-3.5" />
            </a>

            <Link
              href={{
                pathname: `/player/${taskId}`,
                query: {
                  title: preview?.title || "",
                  poster: preview?.thumbnail || "",
                },
              }}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 rounded-md border border-border px-3 py-1.5 text-sm font-medium hover:bg-accent"
            >
              Play <Play className="h-3.5 w-3.5" />
            </Link>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function StatusIcon({ status }: { status: TaskStatus["status"] }) {
  if (status === "done") return <CheckCircle2 className="h-5 w-5 shrink-0 text-primary" />;
  if (status === "failed") return <AlertCircle className="h-5 w-5 shrink-0 text-destructive" />;
  return <Loader2 className="h-5 w-5 shrink-0 animate-spin text-muted-foreground" />;
}
