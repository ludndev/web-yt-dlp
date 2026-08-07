"""Utilities for extracting public video metadata."""

from __future__ import annotations

import logging
from typing import Any

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

logger = logging.getLogger(__name__)


def get_video_metadata(url: str) -> dict[str, Any]:
    """
    Extract public metadata for a video without downloading it.

    Supports any site handled by yt-dlp (YouTube, Vimeo, TikTok, etc.).

    Raises:
        DownloadError: If yt-dlp cannot extract metadata.
    """

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": False,
        "noplaylist": True,
    }

    with YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    thumbnails = info.get("thumbnails") or []

    return {
        # Video
        "id": info.get("id"),
        "url": info.get("webpage_url") or url,
        "title": info.get("title"),
        "description": info.get("description"),
        "duration": info.get("duration"),
        "thumbnail": info.get("thumbnail"),
        "thumbnails": thumbnails,

        # Channel / uploader
        "channel": info.get("channel") or info.get("uploader"),
        "channel_id": info.get("channel_id") or info.get("uploader_id"),
        "channel_url": info.get("channel_url") or info.get("uploader_url"),
        "channel_icon": (
            info.get("channel_thumbnail")
            or info.get("uploader_avatar")
            or info.get("uploader_thumbnail")
        ),

        # Statistics
        "view_count": info.get("view_count"),
        "like_count": info.get("like_count"),
        "comment_count": info.get("comment_count"),
        "channel_follower_count": info.get("channel_follower_count"),

        # Dates
        "upload_date": info.get("upload_date"),
        "release_date": info.get("release_date"),

        # Misc
        "live_status": info.get("live_status"),
        "availability": info.get("availability"),
        "age_limit": info.get("age_limit"),
        "categories": info.get("categories"),
        "tags": info.get("tags"),
        "language": info.get("language"),
        "extractor": info.get("extractor"),
        "extractor_key": info.get("extractor_key"),
    }
