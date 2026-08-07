"use client";

import { useState } from "react";
import { Download, Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { createDownload } from "@/lib/api";

interface DownloadFormProps {
  telegramEnabled: boolean;
  onTaskCreated: (taskId: string, url: string, preview?: any) => void;
}

export function DownloadForm({ telegramEnabled, onTaskCreated }: DownloadFormProps) {
  const [url, setUrl] = useState("");
  const [downloadSpec, setDownloadSpec] = useState("");
  const [notifyTelegram, setNotifyTelegram] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");

    if (!url.trim()) {
      setError("Please paste a video URL.");
      return;
    }

    setSubmitting(true);
    try {
      const { task_id, preview } = await createDownload(
        url.trim(),
        notifyTelegram,
        downloadSpec.trim() || undefined
      );
      onTaskCreated(task_id, url.trim(), preview);
      setUrl("");
      setDownloadSpec("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-4">
      <div className="flex flex-col gap-2 sm:flex-row">
        <Input
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          placeholder="https://www.youtube.com/watch?v=..."
          disabled={submitting}
          className="flex-1"
          aria-label="Video URL"
        />
        <Button type="submit" disabled={submitting}>
          {submitting ? (
            <Loader2 className="mr-2 h-4 w-4 animate-spin" />
          ) : (
            <Download className="mr-2 h-4 w-4" />
          )}
          Download
        </Button>
      </div>

      <div className="flex flex-col gap-2">
        <Label htmlFor="download-spec">Download spec (optional)</Label>
        <Input
          id="download-spec"
          value={downloadSpec}
          onChange={(e) => setDownloadSpec(e.target.value)}
          placeholder="bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
          disabled={submitting}
          aria-label="Download spec"
        />
      </div>

      {telegramEnabled && (
        <div className="flex items-center gap-2">
          <Switch
            id="notify-telegram"
            checked={notifyTelegram}
            onCheckedChange={setNotifyTelegram}
            disabled={submitting}
          />
          <Label htmlFor="notify-telegram">Notify me on Telegram</Label>
        </div>
      )}

      {error && <p className="text-sm text-destructive">{error}</p>}
    </form>
  );
}
