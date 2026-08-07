'use client';

import { useEffect, useState } from "react";
import { createPlayer } from "@videojs/react";
import { VideoSkin, Video, videoFeatures } from "@videojs/react/video";
import "@videojs/react/video/skin.css";

import { ApiError, getTaskStatus, type TaskStatus } from "@/lib/api";

const Player = createPlayer({ features: videoFeatures });

interface VideoPlayerProps {
  taskId: string;
  poster?: string;
}

export function VideoPlayer({ taskId, poster }: VideoPlayerProps) {
  const [task, setTask] = useState<TaskStatus | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let mounted = true;

    getTaskStatus(taskId)
      .then((data) => {
        if (!mounted) return;
        if (data.status !== "done" || !data.download_url) {
          setError("This video is not ready for playback yet.");
          return;
        }
        setTask(data);
      })
      .catch((err) => {
        if (!mounted) return;
        if (err instanceof ApiError && err.status === 401) {
          setError("Authentication required.");
        } else if (err instanceof ApiError && err.status === 404) {
          setError("Task not found.");
        } else {
          setError("Failed to load the video.");
        }
      });

    return () => {
      mounted = false;
    };
  }, [taskId]);

  if (error) {
    return <p className="text-sm text-destructive">{error}</p>;
  }

  if (!task) {
    return <p className="text-sm text-muted-foreground">Loading player...</p>;
  }

  return (
    <Player.Provider>
      <VideoSkin poster={poster || undefined}>
        <Video src={task.download_url} playsInline />
      </VideoSkin>
    </Player.Provider>
  );
}