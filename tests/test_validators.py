"""Unit tests for URL/ID parsing, bitrate validation, and formatting helpers."""

import pytest

from app.validators import (
    ValidationError,
    format_bytes,
    format_duration,
    parse_bool_param,
    parse_quality,
    parse_timestamp,
    parse_youtube_target,
    sanitize_filename,
    validate_job_id,
    validate_trim_range,
)


@pytest.mark.parametrize(
    ("raw_input", "expected_id"),
    [
        ("BaW_jenozKc", "BaW_jenozKc"),
        ("https://www.youtube.com/watch?v=BaW_jenozKc", "BaW_jenozKc"),
        ("https://youtube.com/watch?v=BaW_jenozKc&t=42s&list=PL123", "BaW_jenozKc"),
        ("https://m.youtube.com/watch?v=BaW_jenozKc", "BaW_jenozKc"),
        ("https://music.youtube.com/watch?v=BaW_jenozKc", "BaW_jenozKc"),
        ("https://youtu.be/BaW_jenozKc?si=abc", "BaW_jenozKc"),
        ("https://www.youtube.com/shorts/BaW_jenozKc", "BaW_jenozKc"),
        ("https://www.youtube.com/embed/BaW_jenozKc", "BaW_jenozKc"),
        ("https://www.youtube.com/live/BaW_jenozKc", "BaW_jenozKc"),
        ("https://www.youtube.com/attribution_link?a=abc&u=%2Fwatch%3Fv%3DBaW_jenozKc%26feature%3Dshare", "BaW_jenozKc"),
        ("youtube.com/watch?v=BaW_jenozKc", "BaW_jenozKc"),
    ],
)
def test_parse_youtube_target_valid(raw_input: str, expected_id: str) -> None:
    video_id, canonical = parse_youtube_target(raw_input)
    assert video_id == expected_id
    assert canonical == f"https://www.youtube.com/watch?v={expected_id}"


@pytest.mark.parametrize(
    "bad_input",
    [
        None,
        "",
        "   ",
        "not-a-valid-id",
        "https://vimeo.com/123456",
        "https://evil.example.com/watch?v=BaW_jenozKc",
        "file:///etc/passwd",
        "http://127.0.0.1:8000/watch?v=BaW_jenozKc",
        "https://user:pass@youtube.com/watch?v=BaW_jenozKc",
        "https://www.youtube.com/watch?v=short",
        "https://www.youtube.com/playlist?list=PL123456",
    ],
)
def test_parse_youtube_target_invalid(bad_input: str | None) -> None:
    with pytest.raises(ValidationError):
        parse_youtube_target(bad_input)


@pytest.mark.parametrize(
    ("raw_quality", "expected"),
    [
        (None, 320),
        ("", 320),
        ("320", 320),
        ("320kbps", 320),
        ("256K", 256),
        ("192", 192),
        ("128kbps", 128),
    ],
)
def test_parse_quality_valid(raw_quality: str | None, expected: int) -> None:
    assert parse_quality(raw_quality) == expected


@pytest.mark.parametrize("bad_quality", ["64", "96", "512", "high", "-320", "0"])
def test_parse_quality_invalid(bad_quality: str) -> None:
    with pytest.raises(ValidationError) as exc_info:
        parse_quality(bad_quality)
    assert exc_info.value.code == "INVALID_QUALITY"


def test_parse_bool_param() -> None:
    assert parse_bool_param(None) is False
    assert parse_bool_param("true") is True
    assert parse_bool_param("1") is True
    assert parse_bool_param("false") is False
    with pytest.raises(ValidationError):
        parse_bool_param("maybe")


def test_validate_job_id() -> None:
    assert validate_job_id("AbCd1234_-xy") == "AbCd1234_-xy"
    for bad in ("short", "../etc/passwd", "bad/id", "has space 123"):
        with pytest.raises(ValidationError):
            validate_job_id(bad)


def test_formatting_helpers() -> None:
    assert sanitize_filename('My / Video: "Test"?') == "My Video Test"
    assert sanitize_filename("   ") == "audio"
    assert format_bytes(512) == "512 B"
    assert format_bytes(1536) == "1.5 KB"
    assert format_bytes(int(8.5 * 1024 * 1024)) == "8.5 MB"
    assert format_duration(212) == "03:32"
    assert format_duration(3661) == "01:01:01"
    assert format_duration(None) is None


def test_parse_timestamp_and_trim_range() -> None:
    assert parse_timestamp(None) is None
    assert parse_timestamp("15.5") == 15.5
    assert parse_timestamp("01:30") == 90.0
    assert parse_timestamp("01:02:03") == 3723.0
    assert validate_trim_range(10.0, 25.0) == (10.0, 25.0)

    for bad in ("-5", "01:75", "1:2:3:4", "abc"):
        with pytest.raises(ValidationError):
            parse_timestamp(bad)

    with pytest.raises(ValidationError):
        validate_trim_range(30.0, 20.0)
