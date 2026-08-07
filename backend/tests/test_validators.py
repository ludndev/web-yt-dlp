import socket

import pytest

from app.validators import InvalidURLError, validate_video_url


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "http://example.com/video.mp4",
        "https://vimeo.com/12345  ".strip(),
    ],
)
def test_valid_urls_are_accepted(url):
    # DNS is mocked to a public IP by the autouse mock_public_dns fixture.
    assert validate_video_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "",
        "   ",
        "not a url",
        "ftp://example.com/video.mp4",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "-x",
        "--extractor-args=x",
        "http://",
        "https://",
        "a" * 3000,
    ],
)
def test_invalid_urls_are_rejected(url):
    with pytest.raises(InvalidURLError):
        validate_video_url(url)


def test_none_and_non_string_are_rejected():
    with pytest.raises(InvalidURLError):
        validate_video_url(None)


def test_url_is_stripped():
    assert validate_video_url("  https://example.com/video  ") == "https://example.com/video"


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",  # loopback
        "169.254.169.254",  # link-local / cloud metadata endpoint
        "10.0.0.5",  # private
        "172.16.0.5",  # private
        "192.168.1.5",  # private
        "0.0.0.0",  # unspecified
        "::1",  # IPv6 loopback
    ],
)
def test_urls_resolving_to_internal_addresses_are_rejected(mocker, ip):
    mocker.patch(
        "app.validators.socket.getaddrinfo",
        return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))],
    )
    with pytest.raises(InvalidURLError):
        validate_video_url("http://attacker-controlled.example/x")


def test_unresolvable_host_is_rejected(mocker):
    mocker.patch(
        "app.validators.socket.getaddrinfo", side_effect=socket.gaierror("no such host")
    )
    with pytest.raises(InvalidURLError):
        validate_video_url("http://does-not-resolve.example/x")


def test_rejected_if_any_resolved_address_is_internal(mocker):
    """A hostname resolving to multiple IPs is rejected if any of them is
    internal, not just when all of them are."""
    mocker.patch(
        "app.validators.socket.getaddrinfo",
        return_value=[
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0)),
        ],
    )
    with pytest.raises(InvalidURLError):
        validate_video_url("http://mixed.example/x")
