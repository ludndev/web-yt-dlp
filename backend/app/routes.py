"""HTTP API: enqueue downloads, poll status, and stream progress via SSE."""

import json
import logging
import time

from flask import Blueprint, Response, jsonify, request, stream_with_context

from app.config import config
from app.extensions import redis_client
from app.openapi import OPENAPI_SPEC
from app.progress import get_task, is_terminal
from app.tasks import enqueue_download
from app.validators import InvalidURLError, validate_video_url
from app.utils import DOWNLOAD_FORMAT_SPEC, estimate_download_size, get_video_metadata

logger = logging.getLogger(__name__)

api_bp = Blueprint("api", __name__)

_SSE_POLL_INTERVAL_SECONDS = 1.0
# Sent unconditionally on this cadence even when the task's status hasn't
# changed (e.g. still `pending` in the queue). This is what lets the server
# notice a client that already disconnected: nothing is written to the
# socket while state is unchanged, so a dead peer looks identical to a
# live one until an actual write is attempted and fails. It also keeps
# reverse proxies with an idle-connection timeout (nginx defaults to 60s)
# from killing the stream while a task just sits in the queue.
_SSE_HEARTBEAT_INTERVAL_SECONDS = 15.0
# Safety valve so a client that never disconnects can't hold a worker
# thread/connection open forever.
_SSE_MAX_DURATION_SECONDS = 6 * 3600


@api_bp.get("/health")
def health():
    return jsonify({"status": "ok"})


@api_bp.before_request
def require_api_key():
    if request.method == "OPTIONS" or not config.API_KEY:
        return None

    provided_key = request.headers.get("X-API-Key", "")
    if provided_key != config.API_KEY:
        return jsonify({"error": "Unauthorized."}), 401

    return None


@api_bp.get("/openapi.json")
def openapi_spec():
    """Static OpenAPI spec backing the Swagger UI at /api/docs."""
    return jsonify(OPENAPI_SPEC)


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
    if _is_rate_limited(_client_ip()):
        return (
            jsonify({"error": "Too many download requests. Please try again shortly."}),
            429,
        )

    payload = request.get_json(silent=True) or {}
    raw_url = payload.get("url", "")
    notify_telegram = bool(payload.get("notify_telegram", False)) and config.TELEGRAM_ENABLED
    download_spec = payload.get("download_spec") or None

    try:
        url = validate_video_url(raw_url)
    except InvalidURLError as exc:
        return jsonify({"error": str(exc)}), 400

    try:
        effective_spec = download_spec or DOWNLOAD_FORMAT_SPEC
        estimated_size = estimate_download_size(url, effective_spec)
        if (
            estimated_size is not None
            and config.MAX_FILE_SIZE
            and config.MAX_FILE_SIZE > 0
            and estimated_size > config.MAX_FILE_SIZE
        ):
            return (
                jsonify(
                    {
                        "error": (
                            "This video is estimated to be larger than the configured size limit. "
                            "Please choose a smaller format or raise MAX_FILE_SIZE."
                        ),
                        "estimated_size": estimated_size,
                        "max_file_size": config.MAX_FILE_SIZE,
                    }
                ),
                400,
            )

        preview = get_video_metadata(url, effective_spec)
        task_id = enqueue_download(url, notify_telegram, download_spec)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify({
        "task_id": task_id,
        "preview": preview,
    }), 202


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
        last_write = time.monotonic()

        while time.monotonic() - started < _SSE_MAX_DURATION_SECONDS:
            task = get_task(task_id)

            if task is None:
                # Explicit terminal `status` so the frontend's `status ??
                # "pending"` fallback doesn't spin on "Queued" forever for
                # an expired/unknown task - see TaskCard.tsx.
                yield _sse_event({"status": "failed", "error": "Task not found."})
                return

            view = _public_task_view(task)
            if view != last_payload:
                yield _sse_event(view)
                last_payload = view
                last_write = time.monotonic()
            elif time.monotonic() - last_write >= _SSE_HEARTBEAT_INTERVAL_SECONDS:
                yield ": ping\n\n"
                last_write = time.monotonic()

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


def _client_ip() -> str:
    """Best-effort client IP for rate limiting.

    Just reads `request.remote_addr`. In docker-compose this app is only
    ever reached through nginx (its own port isn't published to the
    host), and `ProxyFix(x_for=1)` in the app factory rewrites
    `remote_addr` from nginx's forwarded header for exactly that one
    trusted hop - so this still resolves to the real client IP rather
    than nginx's container IP, without trusting an arbitrary
    client-suppliable header. A deployment that exposes this app
    directly (no nginx in front) falls back to the literal socket peer,
    which is also correct for that case.
    """
    return request.remote_addr or "unknown"


def _is_rate_limited(client_ip: str) -> bool:
    """Fixed-window rate limit on POST /api/download, keyed by client IP.

    There's no auth by design, so without *some* quota a single client can
    queue unbounded Celery jobs / downloads. This intentionally isn't
    fancy - a Redis INCR+EXPIRE fixed window - since the goal is "stop
    trivial abuse", not precise traffic shaping. Set DOWNLOAD_RATE_LIMIT=0
    to disable.
    """
    if config.DOWNLOAD_RATE_LIMIT <= 0:
        return False

    window = int(time.time() // config.DOWNLOAD_RATE_LIMIT_WINDOW_SECONDS)
    key = f"ratelimit:download:{client_ip}:{window}"
    count = redis_client.incr(key)
    if count == 1:
        redis_client.expire(key, config.DOWNLOAD_RATE_LIMIT_WINDOW_SECONDS)
    return count > config.DOWNLOAD_RATE_LIMIT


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
