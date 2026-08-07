import importlib
import sys

import app.config  # noqa: F401 - ensures app.config is registered in sys.modules

# `app/__init__.py` does `from app.config import config`, which shadows the
# `config` attribute on the `app` package with the Config *instance* - so
# `from app import config` (or `import app.config as x`, which is sugar for
# the same attribute lookup) would hand back the instance, not the module.
# Going through sys.modules gets the actual module, with its _int/_bool
# helpers and importlib.reload() support.
config_module = sys.modules["app.config"]


def test_int_helper_falls_back_to_default_when_unset():
    assert config_module._int(None, 42) == 42


def test_int_helper_falls_back_to_default_when_empty_string():
    # A `.env` line like `MAX_FILE_SIZE=` sets the var to "" rather than
    # leaving it unset - a natural way for an operator to mean "use the
    # default" that must not crash the app at import time.
    assert config_module._int("", 42) == 42
    assert config_module._int("   ", 42) == 42


def test_int_helper_parses_a_real_value():
    assert config_module._int("123", 42) == 123


def test_config_module_survives_empty_numeric_env_vars(monkeypatch):
    """Reload the config module with MAX_FILE_SIZE etc. set to empty
    strings (as `env_file: .env` would pass them through) and confirm it
    doesn't raise ValueError at import time."""
    monkeypatch.setenv("MAX_FILE_SIZE", "")
    monkeypatch.setenv("S3_PRESIGNED_URL_EXPIRY", "")
    monkeypatch.setenv("TASK_TTL_SECONDS", "")
    monkeypatch.setenv("DOWNLOAD_RATE_LIMIT", "")
    monkeypatch.setenv("DOWNLOAD_RATE_LIMIT_WINDOW_SECONDS", "")

    reloaded = importlib.reload(config_module)
    try:
        assert reloaded.config.MAX_FILE_SIZE == 2 * 1024**3
        assert reloaded.config.S3_PRESIGNED_URL_EXPIRY == 86400
        assert reloaded.config.TASK_TTL_SECONDS == 24 * 3600
        assert reloaded.config.DOWNLOAD_RATE_LIMIT == 10
        assert reloaded.config.DOWNLOAD_RATE_LIMIT_WINDOW_SECONDS == 60
    finally:
        # Leave a clean module for tests that run after this one.
        for name in (
            "MAX_FILE_SIZE",
            "S3_PRESIGNED_URL_EXPIRY",
            "TASK_TTL_SECONDS",
            "DOWNLOAD_RATE_LIMIT",
            "DOWNLOAD_RATE_LIMIT_WINDOW_SECONDS",
        ):
            monkeypatch.delenv(name, raising=False)
        importlib.reload(config_module)


def test_s3_public_endpoint_url_defaults_to_none_when_unset(monkeypatch):
    monkeypatch.delenv("S3_PUBLIC_ENDPOINT_URL", raising=False)
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    reloaded = importlib.reload(config_module)
    assert reloaded.config.S3_PUBLIC_ENDPOINT_URL is None


def test_s3_public_endpoint_url_read_when_set(monkeypatch):
    monkeypatch.setenv("S3_PUBLIC_ENDPOINT_URL", "http://localhost:9000")
    reloaded = importlib.reload(config_module)
    try:
        assert reloaded.config.S3_PUBLIC_ENDPOINT_URL == "http://localhost:9000"
    finally:
        monkeypatch.delenv("S3_PUBLIC_ENDPOINT_URL", raising=False)
        importlib.reload(config_module)


def test_public_url_defaults_to_none_when_unset(monkeypatch):
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    reloaded = importlib.reload(config_module)
    assert reloaded.config.PUBLIC_URL is None


def test_public_url_strips_trailing_slash(monkeypatch):
    monkeypatch.setenv("PUBLIC_URL", "https://downloads.example.com/")
    try:
        reloaded = importlib.reload(config_module)
        assert reloaded.config.PUBLIC_URL == "https://downloads.example.com"
    finally:
        monkeypatch.delenv("PUBLIC_URL", raising=False)
        importlib.reload(config_module)


def test_s3_public_endpoint_url_falls_back_to_public_url(monkeypatch):
    monkeypatch.delenv("S3_PUBLIC_ENDPOINT_URL", raising=False)
    monkeypatch.setenv("PUBLIC_URL", "https://downloads.example.com")
    try:
        reloaded = importlib.reload(config_module)
        assert reloaded.config.S3_PUBLIC_ENDPOINT_URL == "https://downloads.example.com"
    finally:
        monkeypatch.delenv("PUBLIC_URL", raising=False)
        importlib.reload(config_module)


def test_s3_public_endpoint_url_explicit_value_wins_over_public_url(monkeypatch):
    monkeypatch.setenv("PUBLIC_URL", "https://downloads.example.com")
    monkeypatch.setenv("S3_PUBLIC_ENDPOINT_URL", "https://storage-only.example.com")
    try:
        reloaded = importlib.reload(config_module)
        assert reloaded.config.S3_PUBLIC_ENDPOINT_URL == "https://storage-only.example.com"
    finally:
        monkeypatch.delenv("PUBLIC_URL", raising=False)
        monkeypatch.delenv("S3_PUBLIC_ENDPOINT_URL", raising=False)
        importlib.reload(config_module)


def test_cors_origins_default_without_public_url(monkeypatch):
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    reloaded = importlib.reload(config_module)
    assert reloaded.config.CORS_ORIGINS == "http://localhost:3000,http://localhost:8080"


def test_cors_origins_appends_public_url_when_using_default(monkeypatch):
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    monkeypatch.setenv("PUBLIC_URL", "https://downloads.example.com")
    try:
        reloaded = importlib.reload(config_module)
        assert reloaded.config.CORS_ORIGINS == (
            "http://localhost:3000,http://localhost:8080,https://downloads.example.com"
        )
    finally:
        monkeypatch.delenv("PUBLIC_URL", raising=False)
        importlib.reload(config_module)


def test_cors_origins_explicit_value_ignores_public_url(monkeypatch):
    """An explicitly-set CORS_ORIGINS always wins outright - PUBLIC_URL
    only fills in the *default*, it never silently extends a value the
    operator already set on purpose."""
    monkeypatch.setenv("PUBLIC_URL", "https://downloads.example.com")
    monkeypatch.setenv("CORS_ORIGINS", "https://only-this.example.com")
    try:
        reloaded = importlib.reload(config_module)
        assert reloaded.config.CORS_ORIGINS == "https://only-this.example.com"
    finally:
        monkeypatch.delenv("PUBLIC_URL", raising=False)
        monkeypatch.delenv("CORS_ORIGINS", raising=False)
        importlib.reload(config_module)
