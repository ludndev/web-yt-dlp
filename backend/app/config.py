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


class Config:
    # --- Redis ---
    REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")

    # --- S3-compatible storage ---
    S3_ENDPOINT_URL = os.environ.get("S3_ENDPOINT_URL", "http://localhost:9000")
    S3_BUCKET = os.environ.get("S3_BUCKET", "downloads")
    S3_ACCESS_KEY = os.environ.get("S3_ACCESS_KEY", "minioadmin")
    S3_SECRET_KEY = os.environ.get("S3_SECRET_KEY", "minioadmin")
    S3_REGION = os.environ.get("S3_REGION", "us-east-1")
    S3_USE_PATH_STYLE = _bool(os.environ.get("S3_USE_PATH_STYLE"), True)
    S3_PRESIGNED_URL_EXPIRY = int(os.environ.get("S3_PRESIGNED_URL_EXPIRY", "86400"))

    # --- Download worker ---
    DOWNLOAD_DIR = os.environ.get("DOWNLOAD_DIR", "/data/downloads")
    MAX_FILE_SIZE = int(os.environ.get("MAX_FILE_SIZE", str(2 * 1024 ** 3)))  # 2GB

    # --- Telegram (optional) ---
    TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

    @property
    def TELEGRAM_ENABLED(self) -> bool:  # noqa: N802 (kept for readability)
        return bool(self.TELEGRAM_BOT_TOKEN and self.TELEGRAM_CHAT_ID)

    # --- Flask ---
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-key")
    CORS_ORIGINS = os.environ.get("CORS_ORIGINS", "http://localhost:3000")

    # --- Task bookkeeping ---
    TASK_TTL_SECONDS = int(os.environ.get("TASK_TTL_SECONDS", str(24 * 3600)))


config = Config()
