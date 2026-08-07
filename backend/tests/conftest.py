import os
import socket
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
from app import routes as routes_module


@pytest.fixture(autouse=True)
def fake_redis(monkeypatch):
    """Replace the real Redis client with an in-memory fake for every test.

    Both app.progress and app.routes import `redis_client` by name (a
    separate binding in each module's namespace), so each needs patching
    individually - patching app.extensions.redis_client alone wouldn't
    reach either, since both already bound their own reference at import
    time.
    """
    fake = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(progress_module, "redis_client", fake)
    monkeypatch.setattr(routes_module, "redis_client", fake)
    yield fake


@pytest.fixture(autouse=True)
def mock_public_dns(mocker):
    """validate_video_url() does a real DNS lookup to block SSRF against
    internal addresses. Default it to resolving anywhere as a public IP so
    tests don't depend on network access; tests that care about the SSRF
    check itself override this within their own body."""
    mocker.patch(
        "app.validators.socket.getaddrinfo",
        return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))],
    )


@pytest.fixture
def app():
    application = create_app()
    application.config.update(TESTING=True)
    return application


@pytest.fixture
def client(app):
    return app.test_client()
