"""Redis-backed task state.

Task state is stored as a Redis hash under key `task:<task_id>`. The Flask
API (producer of the initial record, consumer for /status and /stream) and
the Celery worker (producer of progress updates) all talk to the same
Redis instance, so this module is the single place that knows the schema.

We use a plain hash refreshed on every update rather than pub/sub: it's
simpler to reason about, survives a client reconnecting mid-download (the
current state is always readable), and doesn't require every consumer to
be subscribed at the right time. The SSE endpoint polls this hash.
"""

import time
from typing import Any, Optional

from app.config import config
from app.extensions import redis_client

STATUS_PENDING = "pending"
STATUS_DOWNLOADING = "downloading"
STATUS_UPLOADING = "uploading"
STATUS_DONE = "done"
STATUS_FAILED = "failed"

_TERMINAL_STATUSES = {STATUS_DONE, STATUS_FAILED}


def _key(task_id: str) -> str:
    return f"task:{task_id}"


def create_task(task_id: str, url: str, notify_telegram: bool) -> None:
    """Create the initial state record for a freshly-queued task."""
    now = str(time.time())
    mapping = {
        "task_id": task_id,
        "status": STATUS_PENDING,
        "url": url,
        "notify_telegram": "1" if notify_telegram else "0",
        "percent": "0",
        "speed": "",
        "eta": "",
        "filename": "",
        "error": "",
        "download_url": "",
        "created_at": now,
        "updated_at": now,
    }
    key = _key(task_id)
    redis_client.hset(key, mapping=mapping)
    redis_client.expire(key, config.TASK_TTL_SECONDS)


def update_task(task_id: str, **fields: Any) -> None:
    """Merge `fields` into the task's state hash and refresh its TTL."""
    if not fields:
        return
    fields = {k: ("" if v is None else str(v)) for k, v in fields.items()}
    fields["updated_at"] = str(time.time())
    key = _key(task_id)
    redis_client.hset(key, mapping=fields)
    redis_client.expire(key, config.TASK_TTL_SECONDS)


def get_task(task_id: str) -> Optional[dict]:
    """Return the task's state as a dict, or None if it doesn't exist."""
    key = _key(task_id)
    data = redis_client.hgetall(key)
    if not data:
        return None
    return data


def is_terminal(status: str) -> bool:
    return status in _TERMINAL_STATUSES
