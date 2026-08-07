"""Celery tasks: video download (yt-dlp) + S3 upload, and Telegram
notifications.

The download task never runs inside the Flask request/response cycle -
it's dispatched to a worker so a slow/long download can't block the API.
"""

import logging
import os
import shutil
import time
import uuid

import yt_dlp

from app import progress, s3_client, telegram
from app.celery_app import celery_app
from app.config import config

logger = logging.getLogger(__name__)

_PROGRESS_UPDATE_INTERVAL_SECONDS = 1.0


class MaxFileSizeExceededError(Exception):
    """Raised from a progress hook to abort a download that grew past
    MAX_FILE_SIZE. yt-dlp's own `max_filesize` option only checks a
    known Content-Length up front, so it never fires for chunked/gzipped
    responses or fragmented (e.g. HLS) downloads - this hard-stops those
    cases too, since downloaded_bytes reflects bytes actually written
    regardless of transfer encoding."""


def _task_download_dir(task_id: str) -> str:
    return os.path.join(config.DOWNLOAD_DIR, task_id)


def _make_progress_hook(task_id: str):
    """Build a yt-dlp progress_hook bound to `task_id`.

    Progress updates are throttled so a fast download doesn't flood Redis
    with dozens of writes per second.
    """
    state = {"last_update": 0.0}

    def hook(d: dict) -> None:
        status = d.get("status")

        if status == "downloading":
            downloaded = d.get("downloaded_bytes") or 0
            if config.MAX_FILE_SIZE and config.MAX_FILE_SIZE > 0 and downloaded > config.MAX_FILE_SIZE:
                raise MaxFileSizeExceededError(
                    f"Download exceeded the maximum allowed size of {config.MAX_FILE_SIZE} bytes."
                )

            now = time.monotonic()
            if now - state["last_update"] < _PROGRESS_UPDATE_INTERVAL_SECONDS:
                return
            state["last_update"] = now

            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            percent = round((downloaded / total) * 100, 1) if total else 0

            progress.update_task(
                task_id,
                status=progress.STATUS_DOWNLOADING,
                percent=percent,
                speed=d.get("_speed_str", "").strip(),
                eta=d.get("_eta_str", "").strip(),
            )
        elif status == "finished":
            progress.update_task(
                task_id,
                status=progress.STATUS_DOWNLOADING,
                percent=100,
                speed="",
                eta="",
            )

    return hook


def _find_downloaded_file(task_dir: str) -> str:
    """Return the path of the single file produced in `task_dir`.

    We use a per-task directory rather than trusting yt-dlp's reported
    filename, since postprocessors (format merging, remuxing) can change
    the final extension. Any *.part/*.ytdl leftovers indicate an
    incomplete download and are ignored/cleaned up by the caller.
    """
    entries = [
        f
        for f in os.listdir(task_dir)
        if not f.endswith(".part") and not f.endswith(".ytdl")
    ]
    if len(entries) != 1:
        raise RuntimeError(
            f"Expected exactly one output file in {task_dir}, found {entries!r}"
        )
    return os.path.join(task_dir, entries[0])


@celery_app.task(bind=True, name="app.tasks.download_and_upload")
def download_and_upload(self, task_id: str, url: str, notify_telegram: bool) -> None:
    """Download `url` with yt-dlp, upload the result to S3, then clean up.

    Always leaves the task in a terminal state (`done` or `failed`) and
    always removes the local file/directory, even on error.
    """
    task_dir = _task_download_dir(task_id)

    ydl_opts = {
        "outtmpl": os.path.join(task_dir, "%(title).200B [%(id)s].%(ext)s"),
        "restrictfilenames": True,
        "windowsfilenames": True,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [_make_progress_hook(task_id)],
        "retries": 3,
    }
    if config.MAX_FILE_SIZE and config.MAX_FILE_SIZE > 0:
        ydl_opts["max_filesize"] = config.MAX_FILE_SIZE

    final_status = progress.STATUS_FAILED
    error_message = ""
    download_url = ""

    try:
        os.makedirs(task_dir, exist_ok=True)
        progress.update_task(task_id, status=progress.STATUS_DOWNLOADING, percent=0)

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])

        local_path = _find_downloaded_file(task_dir)
        filename = os.path.basename(local_path)

        progress.update_task(
            task_id, status=progress.STATUS_UPLOADING, filename=filename
        )

        object_key = s3_client.build_object_key(task_id, filename)
        s3_client.upload_file(local_path, object_key)
        download_url = s3_client.generate_presigned_url(object_key)

        final_status = progress.STATUS_DONE
        progress.update_task(
            task_id,
            status=progress.STATUS_DONE,
            percent=100,
            filename=filename,
            download_url=download_url,
        )
    except Exception as exc:  # noqa: BLE001 - report any failure to the client
        logger.exception("Task %s failed", task_id)
        error_message = str(exc) or exc.__class__.__name__
        final_status = progress.STATUS_FAILED
        progress.update_task(task_id, status=progress.STATUS_FAILED, error=error_message)
    finally:
        # Guaranteed local cleanup regardless of outcome.
        shutil.rmtree(task_dir, ignore_errors=True)

    if notify_telegram:
        try:
            if final_status == progress.STATUS_DONE:
                notify_telegram_task.delay(url=url, success=True, detail=download_url)
            else:
                notify_telegram_task.delay(url=url, success=False, detail=error_message)
        except Exception:  # noqa: BLE001 - notification dispatch must never break the flow
            logger.exception("Failed to enqueue Telegram notification for task %s", task_id)


@celery_app.task(name="app.tasks.notify_telegram_task")
def notify_telegram_task(url: str, success: bool, detail: str) -> None:
    """Send a Telegram notification for a finished task.

    Runs as its own task so a slow/unreachable Telegram API never delays
    the main download/upload task, and failures here are swallowed by
    app.telegram.send_message (logged, never raised).
    """
    if success:
        telegram.notify_task_done(url, detail)
    else:
        telegram.notify_task_failed(url, detail)


def enqueue_download(url: str, notify_telegram: bool) -> str:
    """Create the initial task record and enqueue the Celery job.

    Returns the new task_id.
    """
    task_id = str(uuid.uuid4())
    progress.create_task(task_id, url=url, notify_telegram=notify_telegram)
    download_and_upload.apply_async(
        kwargs={"task_id": task_id, "url": url, "notify_telegram": notify_telegram},
        task_id=task_id,
    )
    return task_id
