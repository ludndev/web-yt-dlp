export const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
export const API_KEY_HEADER = "X-API-Key";
export const API_KEY_STORAGE_KEY = "web-yt-dlp:api-key";

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export interface AppConfig {
  telegram_enabled: boolean;
  max_file_size: number;
}

export interface PreviewData {
  id?: string;
  title?: string;
  channel?: string;
  thumbnail?: string;
  duration?: number;
  estimated_size?: number;
  [key: string]: any;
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

export async function getTaskStatus(taskId: string): Promise<TaskStatus> {
  return requestJson<TaskStatus>(`${API_URL}/api/status/${taskId}`, { cache: "no-store" });
}

export function getApiKey(): string {
  if (typeof window === "undefined") return "";
  return window.localStorage.getItem(API_KEY_STORAGE_KEY) || "";
}

export function setApiKey(apiKey: string): void {
  if (typeof window === "undefined") return;
  if (apiKey) {
    window.localStorage.setItem(API_KEY_STORAGE_KEY, apiKey);
  } else {
    window.localStorage.removeItem(API_KEY_STORAGE_KEY);
  }
}

export function clearApiKey(): void {
  setApiKey("");
}

export function buildAuthHeaders(initHeaders?: HeadersInit): Record<string, string> {
  const headers = new Headers(initHeaders);
  const apiKey = getApiKey();
  if (apiKey) {
    headers.set(API_KEY_HEADER, apiKey);
  }
  return Object.fromEntries(headers.entries());
}

async function requestJson<T>(
  url: string,
  init?: RequestInit
): Promise<T> {
  const res = await fetch(url, {
    ...init,
    headers: buildAuthHeaders(init?.headers),
  });

  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new ApiError(data.error || "Request failed", res.status);
  }

  return data as T;
}

export async function getConfig(): Promise<AppConfig> {
  return requestJson<AppConfig>(`${API_URL}/api/config`, { cache: "no-store" });
}

export async function createDownload(
  url: string,
  notifyTelegram: boolean,
  downloadSpec?: string
): Promise<{ task_id: string; preview: PreviewData }> {
  return requestJson<{ task_id: string; preview: PreviewData }>(`${API_URL}/api/download`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      url,
      notify_telegram: notifyTelegram,
      download_spec: downloadSpec,
    }),
  });
}

export function streamUrl(taskId: string): string {
  return `${API_URL}/api/stream/${taskId}`;
}
