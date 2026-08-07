"""Optional Telegram Bot API notifications.

Disabled entirely when TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is unset.
Sending must never raise: a Telegram outage or misconfiguration must not
affect the main download/upload flow, so every failure is caught and
logged here rather than propagated.
"""

import logging

import requests

from app.config import config

logger = logging.getLogger(__name__)

_API_URL = "https://api.telegram.org/bot{token}/sendMessage"
_REQUEST_TIMEOUT_SECONDS = 10


def _redact_token(text: str) -> str:
    """Strip the bot token out of a message before logging it.

    The token is part of the request URL, so `requests` exceptions
    (connection errors, HTTP errors, ...) embed it in their message -
    logging them as-is would put a live credential in the logs.
    """
    if config.TELEGRAM_BOT_TOKEN:
        text = text.replace(config.TELEGRAM_BOT_TOKEN, "***REDACTED***")
    return text


def send_message(text: str) -> bool:
    """Best-effort send of `text` to the configured chat.

    Returns True if the message was accepted by Telegram, False otherwise
    (including when notifications are disabled). Never raises.
    """
    if not config.TELEGRAM_ENABLED:
        return False

    try:
        response = requests.post(
            _API_URL.format(token=config.TELEGRAM_BOT_TOKEN),
            json={"chat_id": config.TELEGRAM_CHAT_ID, "text": text},
            timeout=_REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        return True
    except requests.RequestException as exc:
        logger.error("Failed to send Telegram notification: %s", _redact_token(str(exc)))
        return False


def notify_task_done(url: str, download_url: str) -> bool:
    text = f"✅ Download finished!\nSource: {url}\nFile: {download_url}"
    return send_message(text)


def notify_task_failed(url: str, error: str) -> bool:
    text = f"❌ Download failed.\nSource: {url}\nReason: {error}"
    return send_message(text)
