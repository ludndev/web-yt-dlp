import os

import yt_dlp.utils

from app import progress, tasks


class FakeYDL:
    """Stand-in for yt_dlp.YoutubeDL: writes a fake file and drives the
    caller's progress_hooks the same way the real library would."""

    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def download(self, urls):
        task_dir = os.path.dirname(self.opts["outtmpl"])
        with open(os.path.join(task_dir, "My Video [abc123].mp4"), "wb") as f:
            f.write(b"fake video bytes")

        for hook in self.opts.get("progress_hooks", []):
            hook(
                {
                    "status": "downloading",
                    "downloaded_bytes": 50,
                    "total_bytes": 100,
                    "filename": "My Video [abc123].mp4",
                    "_speed_str": "1.0MiB/s",
                    "_eta_str": "00:05",
                }
            )
            hook({"status": "finished"})
        return 0  # yt-dlp's real return code for "success"


class FailingYDL(FakeYDL):
    """Simulates a real yt-dlp failure (e.g. "video unavailable"). Real
    yt-dlp raises yt_dlp.utils.DownloadError for this class of failure,
    and that message is written to be user-facing already, so it's one of
    the exception types the task treats as safe to surface directly."""

    def download(self, urls):
        raise yt_dlp.utils.DownloadError("video unavailable")


class InternalErrorYDL(FakeYDL):
    """Simulates an unexpected internal failure unrelated to the video
    itself (e.g. a bug, an OS-level error) - as opposed to FailingYDL's
    yt-dlp-authored, user-safe failure."""

    def download(self, urls):
        raise RuntimeError("/data/downloads/some-task-id: internal detail that must not leak")


class SkippedForSizeYDL(FakeYDL):
    """Simulates yt-dlp's own max_filesize skip: no exception, a
    non-zero return code, and no output file - never raises."""

    def download(self, urls):
        return 1


class OversizedYDL(FakeYDL):
    """Simulates a download that keeps growing past MAX_FILE_SIZE without
    yt-dlp's own `max_filesize` catching it (e.g. chunked transfer with no
    upfront Content-Length) - the progress hook itself must abort it."""

    def download(self, urls):
        for hook in self.opts.get("progress_hooks", []):
            hook({"status": "downloading", "downloaded_bytes": 10 ** 12, "total_bytes": None})
        return 0


class TwoStreamOversizedYDL(FakeYDL):
    """Simulates yt-dlp's default bestvideo+bestaudio selection: two
    separate files, each individually under MAX_FILE_SIZE, but together
    over it. A per-file (not cumulative) check would miss this."""

    def download(self, urls):
        for hook in self.opts.get("progress_hooks", []):
            hook({"status": "downloading", "downloaded_bytes": 600, "filename": "video.f137.mp4"})
            hook({"status": "downloading", "downloaded_bytes": 600, "filename": "audio.f140.m4a"})
        return 0


class OversizedOnDiskYDL(FakeYDL):
    """Simulates a download whose reported progress stayed under
    MAX_FILE_SIZE (e.g. the hook was never invoked, or ffmpeg's merged
    output ended up larger than its inputs) but whose final file on disk
    is actually over the cap - only the getsize() backstop catches this."""

    def download(self, urls):
        task_dir = os.path.dirname(self.opts["outtmpl"])
        with open(os.path.join(task_dir, "My Video [abc123].mp4"), "wb") as f:
            f.write(b"x" * 2048)
        return 0


def test_progress_hook_raises_when_max_file_size_exceeded(monkeypatch):
    monkeypatch.setattr(tasks.config, "MAX_FILE_SIZE", 100)
    task_id = "hook-oversized"
    progress.create_task(task_id, url="https://example.com/v", notify_telegram=False)
    hook = tasks._make_progress_hook(task_id)

    try:
        hook({"status": "downloading", "downloaded_bytes": 200, "total_bytes": 1000})
        assert False, "expected MaxFileSizeExceededError"
    except tasks.MaxFileSizeExceededError:
        pass


def _patch_common(mocker, monkeypatch, tmp_path, ydl_class):
    monkeypatch.setattr(tasks.config, "DOWNLOAD_DIR", str(tmp_path))
    mocker.patch("app.tasks.yt_dlp.YoutubeDL", ydl_class)
    mocker.patch("app.tasks.s3_client.upload_file")
    mocker.patch(
        "app.tasks.s3_client.generate_presigned_url",
        return_value="https://s3.example/video.mp4",
    )
    return mocker.patch.object(tasks.notify_telegram_task, "delay")


def test_progress_hook_updates_redis_on_downloading_and_finished():
    task_id = "hook-test"
    progress.create_task(task_id, url="https://example.com/v", notify_telegram=False)
    hook = tasks._make_progress_hook(task_id)

    hook({"status": "downloading", "downloaded_bytes": 25, "total_bytes": 100})
    state = progress.get_task(task_id)
    assert state["status"] == progress.STATUS_DOWNLOADING
    assert state["percent"] == "25.0"

    hook({"status": "finished"})
    state = progress.get_task(task_id)
    assert state["percent"] == "100"


def test_download_and_upload_success(mocker, monkeypatch, tmp_path):
    notify_delay = _patch_common(mocker, monkeypatch, tmp_path, FakeYDL)

    task_id = "task-success"
    progress.create_task(task_id, url="https://example.com/v", notify_telegram=True)

    tasks.download_and_upload(task_id=task_id, url="https://example.com/v", notify_telegram=True)

    state = progress.get_task(task_id)
    assert state["status"] == progress.STATUS_DONE
    assert state["download_url"] == "https://s3.example/video.mp4"
    assert state["filename"] == "My Video [abc123].mp4"
    assert not os.path.exists(os.path.join(str(tmp_path), task_id))

    notify_delay.assert_called_once_with(
        url="https://example.com/v", success=True, detail="https://s3.example/video.mp4"
    )


def test_download_and_upload_failure_still_cleans_up_and_reports_error(
    mocker, monkeypatch, tmp_path
):
    notify_delay = _patch_common(mocker, monkeypatch, tmp_path, FailingYDL)

    task_id = "task-failure"
    progress.create_task(task_id, url="https://example.com/v", notify_telegram=True)

    tasks.download_and_upload(task_id=task_id, url="https://example.com/v", notify_telegram=True)

    state = progress.get_task(task_id)
    assert state["status"] == progress.STATUS_FAILED
    assert "video unavailable" in state["error"]
    assert not os.path.exists(os.path.join(str(tmp_path), task_id))

    notify_delay.assert_called_once_with(
        url="https://example.com/v", success=False, detail=state["error"]
    )


def test_download_and_upload_without_telegram_does_not_notify(mocker, monkeypatch, tmp_path):
    notify_delay = _patch_common(mocker, monkeypatch, tmp_path, FakeYDL)

    task_id = "task-no-notify"
    progress.create_task(task_id, url="https://example.com/v", notify_telegram=False)

    tasks.download_and_upload(task_id=task_id, url="https://example.com/v", notify_telegram=False)

    notify_delay.assert_not_called()


def test_download_and_upload_aborts_when_size_exceeds_max(mocker, monkeypatch, tmp_path):
    _patch_common(mocker, monkeypatch, tmp_path, OversizedYDL)
    monkeypatch.setattr(tasks.config, "MAX_FILE_SIZE", 1024)

    task_id = "task-oversized"
    progress.create_task(task_id, url="https://example.com/v", notify_telegram=False)

    tasks.download_and_upload(task_id=task_id, url="https://example.com/v", notify_telegram=False)

    state = progress.get_task(task_id)
    assert state["status"] == progress.STATUS_FAILED
    assert "exceeded the maximum allowed size" in state["error"]
    assert not os.path.exists(os.path.join(str(tmp_path), task_id))


def test_progress_hook_sums_bytes_across_multiple_files(monkeypatch):
    """bestvideo+bestaudio downloads two files, each with its own
    downloaded_bytes counter starting at 0 - the hook must track a
    task-scoped cumulative total (neither file alone exceeds the cap
    here, but together they do), not just the current file's count."""
    monkeypatch.setattr(tasks.config, "MAX_FILE_SIZE", 1000)
    task_id = "hook-two-files-2"
    progress.create_task(task_id, url="https://example.com/v", notify_telegram=False)
    hook = tasks._make_progress_hook(task_id)

    hook({"status": "downloading", "downloaded_bytes": 600, "filename": "video.mp4"})
    try:
        hook({"status": "downloading", "downloaded_bytes": 600, "filename": "audio.m4a"})
        assert False, "expected MaxFileSizeExceededError from the cumulative total across files"
    except tasks.MaxFileSizeExceededError:
        pass


def test_download_and_upload_aborts_when_two_streams_together_exceed_max(
    mocker, monkeypatch, tmp_path
):
    _patch_common(mocker, monkeypatch, tmp_path, TwoStreamOversizedYDL)
    monkeypatch.setattr(tasks.config, "MAX_FILE_SIZE", 1000)

    task_id = "task-two-stream-oversized"
    progress.create_task(task_id, url="https://example.com/v", notify_telegram=False)

    tasks.download_and_upload(task_id=task_id, url="https://example.com/v", notify_telegram=False)

    state = progress.get_task(task_id)
    assert state["status"] == progress.STATUS_FAILED
    assert "exceeded the maximum allowed size" in state["error"]


def test_download_and_upload_backstop_checks_size_on_disk(mocker, monkeypatch, tmp_path):
    """Even if progress reporting never flagged it, a final file that's
    over the cap must not be uploaded."""
    _patch_common(mocker, monkeypatch, tmp_path, OversizedOnDiskYDL)
    monkeypatch.setattr(tasks.config, "MAX_FILE_SIZE", 1024)
    upload = mocker.patch("app.tasks.s3_client.upload_file")

    task_id = "task-oversized-on-disk"
    progress.create_task(task_id, url="https://example.com/v", notify_telegram=False)

    tasks.download_and_upload(task_id=task_id, url="https://example.com/v", notify_telegram=False)

    state = progress.get_task(task_id)
    assert state["status"] == progress.STATUS_FAILED
    assert "exceeded the maximum allowed size" in state["error"]
    upload.assert_not_called()


def test_download_and_upload_reports_safe_message_when_ytdlp_skips_for_size(
    mocker, monkeypatch, tmp_path
):
    """yt-dlp's own max_filesize skip: download() returns non-zero without
    raising and produces no output file. Must not surface the raw
    "found []" RuntimeError (which included the server's local path)."""
    _patch_common(mocker, monkeypatch, tmp_path, SkippedForSizeYDL)

    task_id = "task-skipped-for-size"
    progress.create_task(task_id, url="https://example.com/v", notify_telegram=False)

    tasks.download_and_upload(task_id=task_id, url="https://example.com/v", notify_telegram=False)

    state = progress.get_task(task_id)
    assert state["status"] == progress.STATUS_FAILED
    assert str(tmp_path) not in state["error"]
    assert task_id not in state["error"]
    assert "could not be downloaded" in state["error"]


def test_download_and_upload_sanitizes_internal_error_messages(mocker, monkeypatch, tmp_path):
    """An exception type this module doesn't specifically vet (a bare
    RuntimeError standing in for e.g. a botocore ClientError that would
    otherwise echo the S3 endpoint/bucket) must not be reflected to the
    client verbatim - only a generic message should reach Redis/the API."""
    notify_delay = _patch_common(mocker, monkeypatch, tmp_path, InternalErrorYDL)

    task_id = "task-internal-error"
    progress.create_task(task_id, url="https://example.com/v", notify_telegram=True)

    tasks.download_and_upload(task_id=task_id, url="https://example.com/v", notify_telegram=True)

    state = progress.get_task(task_id)
    assert state["status"] == progress.STATUS_FAILED
    assert state["error"] == tasks._GENERIC_ERROR_MESSAGE
    assert "internal detail that must not leak" not in state["error"]
    assert str(tmp_path) not in state["error"]

    notify_delay.assert_called_once_with(
        url="https://example.com/v", success=False, detail=tasks._GENERIC_ERROR_MESSAGE
    )


def test_find_downloaded_file_raises_client_safe_error_for_zero_files(tmp_path):
    task_dir = tmp_path / "empty-task"
    task_dir.mkdir()

    try:
        tasks._find_downloaded_file(str(task_dir))
        assert False, "expected DownloadFailedError"
    except tasks.DownloadFailedError as exc:
        assert str(task_dir) not in str(exc)


def test_find_downloaded_file_raises_client_safe_error_for_multiple_files(tmp_path):
    task_dir = tmp_path / "multi-task"
    task_dir.mkdir()
    (task_dir / "video.mp4").write_bytes(b"a")
    (task_dir / "video.mkv").write_bytes(b"b")

    try:
        tasks._find_downloaded_file(str(task_dir))
        assert False, "expected DownloadFailedError"
    except tasks.DownloadFailedError as exc:
        assert str(task_dir) not in str(exc)


def test_enqueue_download_creates_task_record_and_dispatches(mocker):
    apply_async = mocker.patch("app.tasks.download_and_upload.apply_async")

    task_id = tasks.enqueue_download("https://example.com/v", True)

    assert progress.get_task(task_id)["status"] == progress.STATUS_PENDING
    apply_async.assert_called_once_with(
        kwargs={
            "task_id": task_id,
            "url": "https://example.com/v",
            "notify_telegram": True,
            "download_spec": None,
        },
        task_id=task_id,
    )
