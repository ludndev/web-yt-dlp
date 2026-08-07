"""Centralized configuration, read from environment variables with safe defaults.

Every setting has a working default so the app runs out-of-the-box with
docker-compose. Telegram notifications stay disabled unless both
TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are provided.
"""

import os


def _bool(value: str, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _int(value: str, default: int) -> int:
    """Parse an int env var, treating both "unset" and "set but empty"
    (e.g. `MAX_FILE_SIZE=` in a .env file, a common way to mean "use the
    default") as "use the default" instead of crashing at import time."""
    if value is None or value.strip() == "":
        return default
    return int(value)


class Config:
    # --- Redis ---
    REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")

    # --- S3-compatible storage ---
    S3_ENDPOINT_URL = os.environ.get("S3_ENDPOINT_URL", "http://localhost:9000")
    # The endpoint used only to *sign* presigned URLs handed to the browser.
    # This is deliberately separate from S3_ENDPOINT_URL: in docker-compose,
    # the worker/backend talk to S3 over the internal Docker network
    # (`http://rustfs:9000`), but that hostname doesn't resolve from the
    # browser. Rewriting the host on an already-signed URL breaks SigV4
    # (the Host header is part of the signature), so a second client bound
    # to the public-facing endpoint is required. Defaults to
    # S3_ENDPOINT_URL for non-Docker setups where both are the same.
    S3_PUBLIC_ENDPOINT_URL = os.environ.get("S3_PUBLIC_ENDPOINT_URL", "").strip() or None
    # Also the "/storage" path segment browsers request through nginx (see
    # nginx/nginx.conf) - that location forwards to the storage backend
    # with no rewriting, so this name and that path must match.
    S3_BUCKET = os.environ.get("S3_BUCKET", "storage")
    S3_ACCESS_KEY = os.environ.get("S3_ACCESS_KEY", "rustfsadmin")
    S3_SECRET_KEY = os.environ.get("S3_SECRET_KEY", "rustfsadmin")
    S3_REGION = os.environ.get("S3_REGION", "us-east-1")
    S3_USE_PATH_STYLE = _bool(os.environ.get("S3_USE_PATH_STYLE"), True)
    S3_PRESIGNED_URL_EXPIRY = _int(os.environ.get("S3_PRESIGNED_URL_EXPIRY"), 86400)

    # --- Download worker ---
    DOWNLOAD_DIR = os.environ.get("DOWNLOAD_DIR", "/data/downloads")
    MAX_FILE_SIZE = _int(os.environ.get("MAX_FILE_SIZE"), 2 * 1024 ** 3)  # 2GB

    # --- Telegram (optional) ---
    TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

    @property
    def TELEGRAM_ENABLED(self) -> bool:  # noqa: N802 (kept for readability)
        return bool(self.TELEGRAM_BOT_TOKEN and self.TELEGRAM_CHAT_ID)

    # --- Flask ---
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-key")
    # :8080 covers docker-compose's nginx entry point; :3000 covers running
    # the frontend dev server directly against a locally-run backend.
    CORS_ORIGINS = os.environ.get(
        "CORS_ORIGINS", "http://localhost:3000,http://localhost:8080"
    )

    # --- Task bookkeeping ---
    TASK_TTL_SECONDS = _int(os.environ.get("TASK_TTL_SECONDS"), 24 * 3600)

    # --- Rate limiting ---
    # Simple fixed-window limit on POST /api/download per client IP.
    # 0 disables rate limiting entirely.
    DOWNLOAD_RATE_LIMIT = _int(os.environ.get("DOWNLOAD_RATE_LIMIT"), 10)
    DOWNLOAD_RATE_LIMIT_WINDOW_SECONDS = _int(
        os.environ.get("DOWNLOAD_RATE_LIMIT_WINDOW_SECONDS"), 60
    )


config = Config()
