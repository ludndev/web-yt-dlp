import requests

from app import telegram
from app.config import config


def test_disabled_when_not_configured(mocker):
    config.TELEGRAM_BOT_TOKEN = ""
    config.TELEGRAM_CHAT_ID = ""
    post = mocker.patch("app.telegram.requests.post")

    result = telegram.send_message("hello")

    assert result is False
    post.assert_not_called()


def test_sends_message_when_enabled(mocker):
    config.TELEGRAM_BOT_TOKEN = "token123"
    config.TELEGRAM_CHAT_ID = "chat456"
    response = mocker.Mock()
    response.raise_for_status.return_value = None
    post = mocker.patch("app.telegram.requests.post", return_value=response)

    result = telegram.send_message("hello world")

    assert result is True
    post.assert_called_once()
    args, kwargs = post.call_args
    assert args[0] == "https://api.telegram.org/bottoken123/sendMessage"
    assert kwargs["json"] == {"chat_id": "chat456", "text": "hello world"}

    config.TELEGRAM_BOT_TOKEN = ""
    config.TELEGRAM_CHAT_ID = ""


def test_send_failure_is_swallowed(mocker):
    config.TELEGRAM_BOT_TOKEN = "token123"
    config.TELEGRAM_CHAT_ID = "chat456"
    mocker.patch("app.telegram.requests.post", side_effect=requests.ConnectionError("down"))

    result = telegram.send_message("hello")

    assert result is False

    config.TELEGRAM_BOT_TOKEN = ""
    config.TELEGRAM_CHAT_ID = ""


def test_notify_task_done_and_failed_build_expected_text(mocker):
    config.TELEGRAM_BOT_TOKEN = "token123"
    config.TELEGRAM_CHAT_ID = "chat456"
    send = mocker.patch("app.telegram.send_message", return_value=True)

    telegram.notify_task_done("https://example.com/v", "https://s3.example/v.mp4")
    telegram.notify_task_failed("https://example.com/v", "boom")

    assert send.call_count == 2
    assert "https://s3.example/v.mp4" in send.call_args_list[0].args[0]
    assert "boom" in send.call_args_list[1].args[0]

    config.TELEGRAM_BOT_TOKEN = ""
    config.TELEGRAM_CHAT_ID = ""
