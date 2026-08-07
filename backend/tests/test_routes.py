import threading
import time

from app import progress, routes
from app.config import config


def test_health(client):
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.get_json() == {"status": "ok"}


def test_openapi_spec_is_served_and_covers_all_routes(client):
    res = client.get("/api/openapi.json")
    assert res.status_code == 200
    spec = res.get_json()
    assert spec["openapi"].startswith("3.")
    for path in ["/health", "/config", "/download", "/status/{task_id}", "/stream/{task_id}"]:
        assert path in spec["paths"]


def test_swagger_ui_is_mounted(client):
    res = client.get("/api/docs/")
    assert res.status_code == 200
    assert b"swagger" in res.data.lower()


def test_get_config_reflects_telegram_state(client):
    config.TELEGRAM_BOT_TOKEN = ""
    config.TELEGRAM_CHAT_ID = ""
    res = client.get("/api/config")
    assert res.get_json()["telegram_enabled"] is False

    config.TELEGRAM_BOT_TOKEN = "t"
    config.TELEGRAM_CHAT_ID = "c"
    res = client.get("/api/config")
    assert res.get_json()["telegram_enabled"] is True
    config.TELEGRAM_BOT_TOKEN = ""
    config.TELEGRAM_CHAT_ID = ""


def test_create_download_rejects_invalid_url(client):
    res = client.post("/api/download", json={"url": "not-a-url"})
    assert res.status_code == 400
    assert "error" in res.get_json()


def test_api_key_is_required_when_configured(client, mocker, monkeypatch):
    monkeypatch.setattr(routes.config, "API_KEY", "secret")
    estimate = mocker.patch("app.routes.estimate_download_size", return_value=1024)
    preview = mocker.patch(
        "app.routes.get_video_metadata",
        return_value={"title": "Example video", "estimated_size": 1024},
    )
    enqueue = mocker.patch("app.routes.enqueue_download", return_value="task-123")

    unauthorized = client.post(
        "/api/download", json={"url": "https://example.com/v", "notify_telegram": False}
    )

    assert unauthorized.status_code == 401
    assert unauthorized.get_json()["error"] == "Unauthorized."
    estimate.assert_not_called()
    preview.assert_not_called()
    enqueue.assert_not_called()

    authorized = client.post(
        "/api/download",
        json={"url": "https://example.com/v", "notify_telegram": False},
        headers={"X-API-Key": "secret"},
    )

    assert authorized.status_code == 202
    estimate.assert_called_once_with("https://example.com/v", routes.DOWNLOAD_FORMAT_SPEC)
    preview.assert_called_once_with("https://example.com/v", routes.DOWNLOAD_FORMAT_SPEC)
    enqueue.assert_called_once_with("https://example.com/v", False, None)


def test_create_download_enqueues_task(client, mocker):
    estimate = mocker.patch("app.routes.estimate_download_size", return_value=1024)
    mocker.patch(
        "app.routes.get_video_metadata",
        return_value={"title": "Example video", "estimated_size": 1024},
    )
    enqueue = mocker.patch("app.routes.enqueue_download", return_value="task-123")

    res = client.post(
        "/api/download", json={"url": "https://example.com/v", "notify_telegram": False}
    )

    assert res.status_code == 202
    body = res.get_json()
    assert body["task_id"] == "task-123"
    assert "preview" in body
    estimate.assert_called_once_with("https://example.com/v", routes.DOWNLOAD_FORMAT_SPEC)
    enqueue.assert_called_once_with("https://example.com/v", False, None)


def test_create_download_rejects_when_estimated_size_exceeds_limit(client, mocker, monkeypatch):
    monkeypatch.setattr(routes.config, "MAX_FILE_SIZE", 1024)
    estimate = mocker.patch("app.routes.estimate_download_size", return_value=2048)
    enqueue = mocker.patch("app.routes.enqueue_download", return_value="task-123")

    res = client.post(
        "/api/download", json={"url": "https://example.com/v", "notify_telegram": False}
    )

    assert res.status_code == 400
    body = res.get_json()
    assert body["estimated_size"] == 2048
    assert body["max_file_size"] == 1024
    assert "larger than the configured size limit" in body["error"]
    estimate.assert_called_once_with("https://example.com/v", routes.DOWNLOAD_FORMAT_SPEC)
    enqueue.assert_not_called()


def test_create_download_passes_custom_download_spec(client, mocker):
    custom_spec = "best[ext=mp4]"
    estimate = mocker.patch("app.routes.estimate_download_size", return_value=1024)
    preview = mocker.patch(
        "app.routes.get_video_metadata",
        return_value={"title": "Example video", "estimated_size": 1024},
    )
    enqueue = mocker.patch("app.routes.enqueue_download", return_value="task-123")

    res = client.post(
        "/api/download",
        json={
            "url": "https://example.com/v",
            "notify_telegram": False,
            "download_spec": custom_spec,
        },
    )

    assert res.status_code == 202
    estimate.assert_called_once_with("https://example.com/v", custom_spec)
    preview.assert_called_once_with("https://example.com/v", custom_spec)
    enqueue.assert_called_once_with("https://example.com/v", False, custom_spec)


def test_create_download_forces_telegram_off_when_not_configured(client, mocker):
    config.TELEGRAM_BOT_TOKEN = ""
    config.TELEGRAM_CHAT_ID = ""
    mocker.patch("app.routes.estimate_download_size", return_value=1024)
    mocker.patch(
        "app.routes.get_video_metadata",
        return_value={"title": "Example video", "estimated_size": 1024},
    )
    enqueue = mocker.patch("app.routes.enqueue_download", return_value="task-123")

    client.post(
        "/api/download", json={"url": "https://example.com/v", "notify_telegram": True}
    )

    enqueue.assert_called_once_with("https://example.com/v", False, None)


def test_create_download_rate_limited_after_threshold(client, mocker, monkeypatch):
    monkeypatch.setattr(routes.config, "DOWNLOAD_RATE_LIMIT", 2)
    mocker.patch("app.routes.estimate_download_size", return_value=1024)
    mocker.patch(
        "app.routes.get_video_metadata",
        return_value={"title": "Example video", "estimated_size": 1024},
    )
    mocker.patch("app.routes.enqueue_download", return_value="task-x")

    for _ in range(2):
        res = client.post("/api/download", json={"url": "https://example.com/v"})
        assert res.status_code == 202

    res = client.post("/api/download", json={"url": "https://example.com/v"})
    assert res.status_code == 429
    assert "error" in res.get_json()


def test_create_download_rate_limit_disabled_when_zero(client, mocker, monkeypatch):
    monkeypatch.setattr(routes.config, "DOWNLOAD_RATE_LIMIT", 0)
    mocker.patch("app.routes.estimate_download_size", return_value=1024)
    mocker.patch(
        "app.routes.get_video_metadata",
        return_value={"title": "Example video", "estimated_size": 1024},
    )
    mocker.patch("app.routes.enqueue_download", return_value="task-x")

    for _ in range(5):
        res = client.post("/api/download", json={"url": "https://example.com/v"})
        assert res.status_code == 202


def test_create_download_rate_limit_keyed_per_ip(client, mocker, monkeypatch):
    monkeypatch.setattr(routes.config, "DOWNLOAD_RATE_LIMIT", 1)
    mocker.patch("app.routes.estimate_download_size", return_value=1024)
    mocker.patch(
        "app.routes.get_video_metadata",
        return_value={"title": "Example video", "estimated_size": 1024},
    )
    mocker.patch("app.routes.enqueue_download", return_value="task-x")

    res_a = client.post(
        "/api/download",
        json={"url": "https://example.com/v"},
        environ_overrides={"REMOTE_ADDR": "1.1.1.1"},
    )
    res_b = client.post(
        "/api/download",
        json={"url": "https://example.com/v"},
        environ_overrides={"REMOTE_ADDR": "2.2.2.2"},
    )

    assert res_a.status_code == 202
    assert res_b.status_code == 202


def test_rate_limit_keys_off_forwarded_ip_behind_nginx(client, mocker, monkeypatch):
    """In docker-compose, every request's real peer is nginx's container
    IP - ProxyFix(x_for=1) must rewrite remote_addr from X-Forwarded-For
    for exactly that one hop, or the rate limit would key off nginx
    itself and one client's downloads would throttle every other client."""
    monkeypatch.setattr(routes.config, "DOWNLOAD_RATE_LIMIT", 1)
    mocker.patch("app.routes.estimate_download_size", return_value=1024)
    mocker.patch(
        "app.routes.get_video_metadata",
        return_value={"title": "Example video", "estimated_size": 1024},
    )
    mocker.patch("app.routes.enqueue_download", return_value="task-x")

    def post_as(nginx_peer_ip, forwarded_for):
        return client.post(
            "/api/download",
            json={"url": "https://example.com/v"},
            environ_overrides={"REMOTE_ADDR": nginx_peer_ip},
            headers={"X-Forwarded-For": forwarded_for},
        )

    # Same simulated nginx peer IP for both, different real clients behind
    # it via X-Forwarded-For - both should get their own quota.
    res_a = post_as("172.20.0.5", "203.0.113.10")
    res_b = post_as("172.20.0.5", "203.0.113.20")
    assert res_a.status_code == 202
    assert res_b.status_code == 202

    # A second request from the *same* forwarded client now hits the limit.
    res_a_again = post_as("172.20.0.5", "203.0.113.10")
    assert res_a_again.status_code == 429


def test_get_status_unknown_task_returns_404(client):
    res = client.get("/api/status/does-not-exist")
    assert res.status_code == 404


def test_get_status_returns_task_state(client):
    progress.create_task("task-abc", url="https://example.com/v", notify_telegram=False)
    progress.update_task("task-abc", status=progress.STATUS_DOWNLOADING, percent=42)

    res = client.get("/api/status/task-abc")

    assert res.status_code == 200
    body = res.get_json()
    assert body["task_id"] == "task-abc"
    assert body["status"] == "downloading"
    assert body["percent"] == 42.0


def test_stream_unknown_task_emits_error_event(client):
    res = client.get("/api/stream/does-not-exist")
    assert res.status_code == 200
    assert res.mimetype == "text/event-stream"
    body = res.get_data(as_text=True)
    assert "Task not found" in body
    # Must carry an explicit terminal status - otherwise the frontend's
    # `status ?? "pending"` fallback renders this as "Queued" forever
    # instead of surfacing the error (see TaskCard.tsx).
    assert '"status": "failed"' in body


def test_stream_terminal_task_emits_single_event_and_closes(client):
    progress.create_task("task-done", url="https://example.com/v", notify_telegram=False)
    progress.update_task(
        "task-done",
        status=progress.STATUS_DONE,
        percent=100,
        download_url="https://s3.example/video.mp4",
    )

    res = client.get("/api/stream/task-done")

    body = res.get_data(as_text=True)
    assert "data: " in body
    assert '"status": "done"' in body
    assert "https://s3.example/video.mp4" in body


def test_stream_pending_task_emits_heartbeat_while_unchanged(client, monkeypatch):
    """A task that stays `pending` (still queued) must not go completely
    silent - a heartbeat is what lets the server notice a client that
    already disconnected, since no other bytes are written while state is
    unchanged. Uses a background thread to flip the task to `done` after
    a couple of heartbeats so the generator (and the test) terminate."""
    monkeypatch.setattr(routes, "_SSE_POLL_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(routes, "_SSE_HEARTBEAT_INTERVAL_SECONDS", 0.02)

    progress.create_task("task-heartbeat", url="https://example.com/v", notify_telegram=False)

    def finish_later():
        time.sleep(0.1)
        progress.update_task("task-heartbeat", status=progress.STATUS_DONE, percent=100)

    threading.Thread(target=finish_later, daemon=True).start()

    res = client.get("/api/stream/task-heartbeat")
    body = res.get_data(as_text=True)

    assert ": ping" in body
    assert '"status": "done"' in body


def test_stream_stops_at_max_duration_without_heartbeat_spam(client, monkeypatch):
    """Sanity check on the safety valve: once _SSE_MAX_DURATION_SECONDS
    elapses the generator must stop even if the task never reaches a
    terminal state (guards against the heartbeat change accidentally
    making the loop run forever)."""
    monkeypatch.setattr(routes, "_SSE_POLL_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(routes, "_SSE_HEARTBEAT_INTERVAL_SECONDS", 0.05)
    monkeypatch.setattr(routes, "_SSE_MAX_DURATION_SECONDS", 0.03)

    progress.create_task("task-never-finishes", url="https://example.com/v", notify_telegram=False)

    res = client.get("/api/stream/task-never-finishes")
    body = res.get_data(as_text=True)

    assert '"status": "pending"' in body
