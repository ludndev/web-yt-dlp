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
from app.utils import DOWNLOAD_FORMAT_SPEC

logger = logging.getLogger(__name__)

_PROGRESS_UPDATE_INTERVAL_SECONDS = 1.0


class MaxFileSizeExceededError(Exception):
    """Raised from a progress hook to abort a download that grew past
    MAX_FILE_SIZE. yt-dlp's own `max_filesize` option only checks a
    known Content-Length up front, so it never fires for chunked/gzipped
    responses or fragmented (e.g. HLS) downloads - this hard-stops those
    cases too, since downloaded_bytes reflects bytes actually written
    regardless of transfer encoding.

    Message text is written to be safe to show directly to API clients:
    it never includes a filesystem path or other internal detail."""


class DownloadFailedError(Exception):
    """Raised when yt-dlp finishes without producing a usable output file
    and without itself raising - e.g. `ydl.download()` returns a non-zero
    code because a format was skipped for exceeding `max_filesize`, or the
    task directory ends up with zero (or more than one) output file.

    Message text is written to be safe to show directly to API clients:
    it never includes a filesystem path or other internal detail. The
    caller is expected to log the full detail (including the path)
    separately before raising this."""


# Exception types whose message text is safe to hand back to API clients
# verbatim: MaxFileSizeExceededError/DownloadFailedError are authored by
# this module specifically to avoid leaking internal detail (see their
# docstrings), and yt_dlp.utils.DownloadError's messages are yt-dlp's own
# user-facing CLI output. Anything else (a bare RuntimeError, a botocore
# ClientError echoing the S3 endpoint/bucket, ...) is an internal detail
# and gets replaced with a generic message instead of being reflected
# straight into an unauthenticated API response.
_CLIENT_SAFE_ERROR_TYPES = (
    MaxFileSizeExceededError,
    DownloadFailedError,
    yt_dlp.utils.DownloadError,
)
_GENERIC_ERROR_MESSAGE = "The download failed due to an internal error. Please try again later."


def _task_download_dir(task_id: str) -> str:
    return os.path.join(config.DOWNLOAD_DIR, task_id)


def _make_progress_hook(task_id: str):
    """Build a yt-dlp progress_hook bound to `task_id`.

    Progress updates are throttled so a fast download doesn't flood Redis
    with dozens of writes per second.
    """
    # bytes_by_file tracks downloaded_bytes per source file rather than
    # relying on a single running counter: yt-dlp's default format
    # selection (bestvideo+bestaudio) downloads video and audio as two
    # separate files, each restarting its own downloaded_bytes at 0. A
    # single counter would let each file individually reach MAX_FILE_SIZE
    # (i.e. up to ~2x the cap for the task) before the hook ever fires.
    # Keying by filename and summing gives a task-scoped total instead.
    state = {"last_update": 0.0, "bytes_by_file": {}}

    def hook(d: dict) -> None:
        status = d.get("status")

        if status == "downloading":
            filename = d.get("filename") or d.get("tmpfilename") or "unknown"
            downloaded = d.get("downloaded_bytes") or 0
            state["bytes_by_file"][filename] = downloaded
            cumulative = sum(state["bytes_by_file"].values())

            if config.MAX_FILE_SIZE and config.MAX_FILE_SIZE > 0 and cumulative > config.MAX_FILE_SIZE:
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

    Raises DownloadFailedError (a client-safe message, no path) rather
    than a raw RuntimeError - the most common zero-file cause is yt-dlp
    silently skipping a format that exceeded max_filesize (see
    `download_and_upload`'s return-code check), which used to surface to
    API clients as an opaque "found []" error including the server's
    local filesystem path.
    """
    entries = [
        f
        for f in os.listdir(task_dir)
        if not f.endswith(".part") and not f.endswith(".ytdl")
    ]
    if len(entries) != 1:
        logger.error(
            "Expected exactly one output file in %s, found %r", task_dir, entries
        )
        if not entries:
            raise DownloadFailedError(
                "The download did not produce a file. The video may be "
                "unavailable, private, or exceed the configured size limit."
            )
        raise DownloadFailedError(
            "The download produced unexpected output. Please try again."
        )
    return os.path.join(task_dir, entries[0])


@celery_app.task(bind=True, name="app.tasks.download_and_upload")
def download_and_upload(
    self, task_id: str, url: str, notify_telegram: bool, download_spec: str | None = None
) -> None:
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
        # Prefer mp4 container: pick mp4-capable video+audio and remux to mp4.
        # Falls back to best available mp4 or any best format.
        "format": download_spec or DOWNLOAD_FORMAT_SPEC,
        "merge_output_format": "mp4",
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
            return_code = ydl.download([url])

        if return_code != 0:
            # yt-dlp doesn't always raise on failure - e.g. a format whose
            # Content-Length is known up front and exceeds max_filesize is
            # silently *skipped*: it logs a message, returns non-zero, and
            # download() returns normally. Without this check, control
            # fell through to _find_downloaded_file finding zero files.
            raise DownloadFailedError(
                "The video could not be downloaded. It may be unavailable "
                "or exceed the configured size limit."
            )

        local_path = _find_downloaded_file(task_dir)
        filename = os.path.basename(local_path)

        # Backstop on-disk size check before upload. The progress hook's
        # check (above) is the primary guard and is usually enough, but
        # this catches anything it can miss - e.g. ffmpeg's merged output
        # ending up larger than the sum of the individual streams it was
        # built from, or a hook that yt-dlp didn't end up invoking for
        # some code path.
        on_disk_size = os.path.getsize(local_path)
        if config.MAX_FILE_SIZE and config.MAX_FILE_SIZE > 0 and on_disk_size > config.MAX_FILE_SIZE:
            raise MaxFileSizeExceededError(
                f"Download exceeded the maximum allowed size of {config.MAX_FILE_SIZE} bytes."
            )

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
        # Full detail (including anything internal - paths, S3 endpoint,
        # bucket names, stack trace) always goes to the server log. Only a
        # vetted subset of exception types gets their message text handed
        # back to the (unauthenticated) API client verbatim; anything else
        # is replaced with a generic message so internal detail can't leak
        # through /api/status or /api/stream.
        logger.exception("Task %s failed", task_id)
        if isinstance(exc, _CLIENT_SAFE_ERROR_TYPES):
            error_message = str(exc) or exc.__class__.__name__
        else:
            error_message = _GENERIC_ERROR_MESSAGE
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


def enqueue_download(url: str, notify_telegram: bool, download_spec: str | None = None) -> str:
    """Create the initial task record and enqueue the Celery job.

    Returns the new task_id.
    """
    task_id = str(uuid.uuid4())
    progress.create_task(task_id, url=url, notify_telegram=notify_telegram)
    download_and_upload.apply_async(
        kwargs={
            "task_id": task_id,
            "url": url,
            "notify_telegram": notify_telegram,
            "download_spec": download_spec,
        },
        task_id=task_id,
    )
    return task_id
