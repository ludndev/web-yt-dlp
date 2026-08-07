"""Input validation helpers.

The most security-sensitive piece of this app is the user-supplied URL: it
is handed to yt-dlp (via its Python API, never a shell) and yt-dlp itself
resolves which "extractor" handles it. We don't need to allow-list
platforms, but we do reject anything that isn't a plain http(s) URL so a
client can't smuggle a local file path, a `file://` URL, or an
option-like string into the pipeline.

We also block requests to private/loopback/link-local addresses. Without
this, yt-dlp's generic extractor happily treats *any* URL whose response
doesn't look like HTML as a direct media file: pointed at an internal
service (e.g. the cloud metadata endpoint, or RustFS/Redis on the docker
network), it would download that response and upload it to the public
bucket, handing the attacker a signed link to read it back - an
unauthenticated SSRF-to-exfiltration path. This check is a mitigation,
not a complete guarantee: DNS can change between this check and the
worker's own connection (DNS rebinding), and redirects are not re-checked.
Locking that down fully would require an egress proxy/allowlist at the
network level, which is out of scope for application code.
"""

import ipaddress
import socket
from urllib.parse import urlparse

MAX_URL_LENGTH = 2048
_ALLOWED_SCHEMES = {"http", "https"}


class InvalidURLError(ValueError):
    """Raised when a submitted URL fails validation."""


def _is_unsafe_address(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def _assert_public_hostname(hostname: str) -> None:
    """Reject hostnames that resolve to private/internal network ranges."""
    try:
        addr_infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror as exc:
        raise InvalidURLError("Could not resolve host.") from exc

    resolved_ips = {info[4][0] for info in addr_infos}
    if not resolved_ips or any(_is_unsafe_address(ip) for ip in resolved_ips):
        raise InvalidURLError("This host is not allowed.")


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

    if not parsed.netloc or not parsed.hostname:
        raise InvalidURLError("Invalid URL.")

    _assert_public_hostname(parsed.hostname)

    return url
