"""Celery application definition, shared by the API (to enqueue tasks) and
the worker process (to execute them)."""

from celery import Celery

from app.config import config

celery_app = Celery(
    "web_yt_dlp",
    broker=config.REDIS_URL,
    backend=config.REDIS_URL,
    include=["app.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    result_expires=config.TASK_TTL_SECONDS,
    task_track_started=True,
    # A stuck/hanging download shouldn't occupy a worker forever.
    task_time_limit=6 * 3600,
    task_soft_time_limit=6 * 3600 - 60,
)
