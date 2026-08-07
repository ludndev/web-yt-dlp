"""Shared client instances (Redis) used across the Flask app and Celery workers."""

import redis

from app.config import config

# decode_responses=True: we only ever store/read text (JSON strings, plain
# fields) in Redis for this app, never binary payloads.
redis_client = redis.from_url(config.REDIS_URL, decode_responses=True)
