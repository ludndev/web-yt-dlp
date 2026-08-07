from app import progress
from app.config import config


def test_health(client):
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.get_json() == {"status": "ok"}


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


def test_create_download_enqueues_task(client, mocker):
    enqueue = mocker.patch("app.routes.enqueue_download", return_value="task-123")

    res = client.post(
        "/api/download", json={"url": "https://example.com/v", "notify_telegram": False}
    )

    assert res.status_code == 202
    assert res.get_json() == {"task_id": "task-123"}
    enqueue.assert_called_once_with("https://example.com/v", False)


def test_create_download_forces_telegram_off_when_not_configured(client, mocker):
    config.TELEGRAM_BOT_TOKEN = ""
    config.TELEGRAM_CHAT_ID = ""
    enqueue = mocker.patch("app.routes.enqueue_download", return_value="task-123")

    client.post(
        "/api/download", json={"url": "https://example.com/v", "notify_telegram": True}
    )

    enqueue.assert_called_once_with("https://example.com/v", False)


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
    assert b"Task not found" in res.get_data()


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
