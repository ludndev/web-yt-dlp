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
