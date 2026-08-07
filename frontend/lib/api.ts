export const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export interface AppConfig {
  telegram_enabled: boolean;
  max_file_size: number;
}

export interface TaskStatus {
  task_id: string;
  status: "pending" | "downloading" | "uploading" | "done" | "failed";
  percent: number;
  speed: string;
  eta: string;
  filename: string;
  error: string;
  download_url: string;
}

export async function getConfig(): Promise<AppConfig> {
  const res = await fetch(`${API_URL}/api/config`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to load config");
  return res.json();
}

export async function createDownload(
  url: string,
  notifyTelegram: boolean,
  downloadSpec?: string
): Promise<{ task_id: string; preview: any }> {
  const res = await fetch(`${API_URL}/api/download`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      url,
      notify_telegram: notifyTelegram,
      download_spec: downloadSpec,
    }),
  });
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data.error || "Failed to start download");
  }
  return data;
}

export function streamUrl(taskId: string): string {
  return `${API_URL}/api/stream/${taskId}`;
}
