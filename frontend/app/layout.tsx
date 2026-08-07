import type { Metadata } from "next";

import "./globals.css";

export const metadata: Metadata = {
  title: "web-yt-dlp",
  description: "Download videos from YouTube and other platforms.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
