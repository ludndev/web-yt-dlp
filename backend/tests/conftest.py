import os
import sys

os.environ.setdefault("REDIS_URL", "redis://localhost:6379/15")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "")
os.environ.setdefault("TELEGRAM_CHAT_ID", "")
os.environ.setdefault("DOWNLOAD_DIR", "/tmp/web-yt-dlp-tests")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fakeredis
import pytest

from app import create_app
from app import progress as progress_module


@pytest.fixture(autouse=True)
def fake_redis(monkeypatch):
    """Replace the real Redis client with an in-memory fake for every test."""
    fake = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(progress_module, "redis_client", fake)
    yield fake


@pytest.fixture
def app():
    application = create_app()
    application.config.update(TESTING=True)
    return application


@pytest.fixture
def client(app):
    return app.test_client()
