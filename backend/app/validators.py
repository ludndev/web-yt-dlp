"""Input validation helpers.

The most security-sensitive piece of this app is the user-supplied URL: it
is handed to yt-dlp (via its Python API, never a shell) and yt-dlp itself
resolves which "extractor" handles it. We don't need to allow-list
platforms, but we do reject anything that isn't a plain http(s) URL so a
client can't smuggle a local file path, a `file://` URL, or an
option-like string into the pipeline.
"""

from urllib.parse import urlparse

MAX_URL_LENGTH = 2048
_ALLOWED_SCHEMES = {"http", "https"}


class InvalidURLError(ValueError):
    """Raised when a submitted URL fails validation."""


def validate_video_url(raw_url: str) -> str:
    """Validate and normalize a user-submitted video URL.

    Returns the stripped URL on success, raises InvalidURLError otherwise.
    """
    if not raw_url or not isinstance(raw_url, str):
        raise InvalidURLError("URL is required.")

    url = raw_url.strip()

    if not url:
        raise InvalidURLError("URL is required.")

    if len(url) > MAX_URL_LENGTH:
        raise InvalidURLError("URL is too long.")

    # yt-dlp's Python API takes URLs as plain list items, never through a
    # shell/CLI parser, so a leading "-" cannot be interpreted as an
    # option. We still reject it: it's never a valid URL and rejecting it
    # early avoids relying on that implementation detail.
    if url.startswith("-"):
        raise InvalidURLError("Invalid URL.")

    try:
        parsed = urlparse(url)
    except ValueError as exc:
        raise InvalidURLError("Invalid URL.") from exc

    if parsed.scheme not in _ALLOWED_SCHEMES:
        raise InvalidURLError("Only http:// and https:// URLs are supported.")

    if not parsed.netloc:
        raise InvalidURLError("Invalid URL.")

    return url
