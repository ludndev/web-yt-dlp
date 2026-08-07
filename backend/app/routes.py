"""HTTP API: enqueue downloads, poll status, and stream progress via SSE."""

import json
import logging
import time

from flask import Blueprint, Response, jsonify, request, stream_with_context

from app.config import config
from app.progress import get_task, is_terminal
from app.tasks import enqueue_download
from app.validators import InvalidURLError, validate_video_url

logger = logging.getLogger(__name__)

api_bp = Blueprint("api", __name__)

_SSE_POLL_INTERVAL_SECONDS = 1.0
# Safety valve so a client that never disconnects can't hold a worker
# thread/connection open forever.
_SSE_MAX_DURATION_SECONDS = 6 * 3600


@api_bp.get("/health")
def health():
    return jsonify({"status": "ok"})


@api_bp.get("/config")
def get_config():
    """Public, non-secret config the frontend needs to render itself
    (e.g. whether to show the Telegram notification toggle at all)."""
    return jsonify(
        {
            "telegram_enabled": config.TELEGRAM_ENABLED,
            "max_file_size": config.MAX_FILE_SIZE,
        }
    )


@api_bp.post("/download")
def create_download():
    payload = request.get_json(silent=True) or {}
    raw_url = payload.get("url", "")
    notify_telegram = bool(payload.get("notify_telegram", False)) and config.TELEGRAM_ENABLED

    try:
        url = validate_video_url(raw_url)
    except InvalidURLError as exc:
        return jsonify({"error": str(exc)}), 400

    task_id = enqueue_download(url, notify_telegram)
    return jsonify({"task_id": task_id}), 202


@api_bp.get("/status/<task_id>")
def get_status(task_id: str):
    task = get_task(task_id)
    if task is None:
        return jsonify({"error": "Task not found."}), 404
    return jsonify(_public_task_view(task))


@api_bp.get("/stream/<task_id>")
def stream_status(task_id: str):
    """Server-Sent Events stream of task status until it reaches a
    terminal state (`done` / `failed`) or the task disappears/expires."""

    def generate():
        started = time.monotonic()
        last_payload = None

        while time.monotonic() - started < _SSE_MAX_DURATION_SECONDS:
            task = get_task(task_id)

            if task is None:
                yield _sse_event({"error": "Task not found."})
                return

            view = _public_task_view(task)
            if view != last_payload:
                yield _sse_event(view)
                last_payload = view

            if is_terminal(view["status"]):
                return

            time.sleep(_SSE_POLL_INTERVAL_SECONDS)

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


def _sse_event(data: dict) -> str:
    return f"data: {json.dumps(data)}\n\n"


def _public_task_view(task: dict) -> dict:
    """Shape the raw Redis hash into the JSON contract clients rely on."""
    return {
        "task_id": task.get("task_id"),
        "status": task.get("status"),
        "percent": float(task.get("percent") or 0),
        "speed": task.get("speed") or "",
        "eta": task.get("eta") or "",
        "filename": task.get("filename") or "",
        "error": task.get("error") or "",
        "download_url": task.get("download_url") or "",
    }
