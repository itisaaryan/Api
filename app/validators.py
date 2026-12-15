"""Input validation, YouTube URL/ID parsing, timestamp parsing, and formatting utilities."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

ALLOWED_BITRATES = frozenset({128, 192, 256, 320})
DEFAULT_BITRATE = 320

_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

_YOUTUBE_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtube-nocookie.com",
        "www.youtube-nocookie.com",
        "youtu.be",
        "www.youtu.be",
    }
)


@dataclass
class ValidationError(Exception):
    """Structured client validation error."""

    message: str
    code: str = "VALIDATION_ERROR"
    status_code: int = 400


def parse_youtube_target(raw_input: str | None) -> tuple[str, str]:
    """Validate a YouTube video URL or 11-character video ID.

    Returns ``(video_id, canonical_watch_url)``.
    """
    if raw_input is None or not raw_input.strip():
        raise ValidationError(
            message="Missing required 'url' parameter (YouTube URL or video ID).",
            code="MISSING_URL",
            status_code=400,
        )

    value = raw_input.strip()
    if _VIDEO_ID_RE.match(value):
        return value, f"https://www.youtube.com/watch?v={value}"

    candidate = value
    if "://" not in candidate and candidate.lower().startswith(
        ("youtube.com/", "www.youtube.com/", "m.youtube.com/", "music.youtube.com/", "youtu.be/")
    ):
        candidate = f"https://{candidate}"

    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https"}:
        raise ValidationError(
            message="Invalid YouTube URL or video ID. Provide a valid YouTube link or 11-character video ID.",
            code="INVALID_URL",
            status_code=400,
        )
    if parsed.username or parsed.password:
        raise ValidationError(
            message="URLs with embedded credentials are not permitted.",
            code="INVALID_URL",
            status_code=400,
        )

    hostname = (parsed.hostname or "").lower().rstrip(".")
    if hostname not in _YOUTUBE_HOSTS:
        raise ValidationError(
            message="Only YouTube URLs (youtube.com, youtu.be, music.youtube.com) or YouTube video IDs are supported.",
            code="UNSUPPORTED_DOMAIN",
            status_code=400,
        )

    video_id = _extract_video_id(hostname, parsed.path, parsed.query)
    if not video_id or not _VIDEO_ID_RE.match(video_id):
        raise ValidationError(
            message="Could not locate a valid YouTube video ID in the provided URL.",
            code="INVALID_VIDEO_ID",
            status_code=400,
        )

    return video_id, f"https://www.youtube.com/watch?v={video_id}"


def _extract_video_id(hostname: str, path: str, query: str) -> str | None:
    parts = [segment for segment in path.split("/") if segment]
    if hostname in {"youtu.be", "www.youtu.be"}:
        return parts[0] if parts else None

    if parts and parts[0] == "attribution_link":
        params = parse_qs(query, keep_blank_values=False)
        inner = params.get("u", [None])[0]
        if inner:
            inner_parsed = urlparse(inner)
            return _extract_video_id(hostname, inner_parsed.path, inner_parsed.query)

    if not parts or parts[0] == "watch":
        params = parse_qs(query, keep_blank_values=False)
        values = params.get("v")
        if values:
            return values[0].strip()

    if len(parts) >= 2 and parts[0] in {"shorts", "embed", "live", "v"}:
        return parts[1].strip()

    return None


def parse_quality(raw_quality: str | int | None) -> int:
    """Validate and normalize the requested MP3 bitrate."""
    if raw_quality is None:
        return DEFAULT_BITRATE
    if isinstance(raw_quality, int) and not isinstance(raw_quality, bool):
        if raw_quality in ALLOWED_BITRATES:
            return raw_quality
        raise ValidationError(
            message=f"Unsupported quality '{raw_quality}kbps'. Allowed bitrates: 320, 256, 192, 128.",
            code="INVALID_QUALITY",
            status_code=400,
        )

    cleaned = str(raw_quality).strip().lower()
    if not cleaned:
        return DEFAULT_BITRATE

    for suffix in ("kbps", "k"):
        if cleaned.endswith(suffix):
            cleaned = cleaned[: -len(suffix)].strip()
            break

    try:
        bitrate = int(cleaned)
    except ValueError as exc:
        raise ValidationError(
            message=f"Invalid quality '{raw_quality}'. Supported bitrates: 320, 256, 192, 128.",
            code="INVALID_QUALITY",
            status_code=400,
        ) from exc

    if bitrate not in ALLOWED_BITRATES:
        raise ValidationError(
            message=f"Unsupported quality '{bitrate}kbps'. Allowed bitrates: 320, 256, 192, 128.",
            code="INVALID_QUALITY",
            status_code=400,
        )
    return bitrate


def parse_bool_param(raw_value: str | bool | None, default: bool = False) -> bool:
    """Parse an optional boolean query/body parameter."""
    if raw_value is None:
        return default
    if isinstance(raw_value, bool):
        return raw_value
    normalized = str(raw_value).strip().lower()
    if not normalized:
        return default
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValidationError(
        message=f"Invalid boolean parameter value '{raw_value}'. Use true or false.",
        code="INVALID_PARAMETER",
        status_code=400,
    )


def parse_timestamp(raw_value: str | int | float | None, field_name: str = "timestamp") -> float | None:
    """Parse a non-negative audio timestamp in seconds, MM:SS, or HH:MM:SS format."""
    if raw_value is None:
        return None
    if isinstance(raw_value, (int, float)) and not isinstance(raw_value, bool):
        val = float(raw_value)
        if val < 0:
            raise ValidationError(
                message=f"Parameter '{field_name}' must be >= 0.",
                code="INVALID_TIMESTAMP",
                status_code=400,
            )
        return round(val, 3)

    text = str(raw_value).strip()
    if not text:
        return None
    if ":" not in text:
        try:
            val = float(text)
        except ValueError as exc:
            raise ValidationError(
                message=f"Invalid '{field_name}' value '{raw_value}'. Use seconds or MM:SS / HH:MM:SS.",
                code="INVALID_TIMESTAMP",
                status_code=400,
            ) from exc
        if val < 0:
            raise ValidationError(
                message=f"Parameter '{field_name}' must be >= 0.",
                code="INVALID_TIMESTAMP",
                status_code=400,
            )
        return round(val, 3)

    parts = text.split(":")
    if len(parts) not in (2, 3):
        raise ValidationError(
            message=f"Invalid '{field_name}' value '{raw_value}'. Use seconds, MM:SS, or HH:MM:SS.",
            code="INVALID_TIMESTAMP",
            status_code=400,
        )
    try:
        nums = [float(part) for part in parts]
    except ValueError as exc:
        raise ValidationError(
            message=f"Invalid '{field_name}' value '{raw_value}'.",
            code="INVALID_TIMESTAMP",
            status_code=400,
        ) from exc

    if any(num < 0 for num in nums):
        raise ValidationError(
            message=f"Parameter '{field_name}' cannot contain negative numbers.",
            code="INVALID_TIMESTAMP",
            status_code=400,
        )
    if len(nums) == 2:
        minutes, seconds = nums
        if seconds >= 60:
            raise ValidationError(
                message=f"Invalid '{field_name}' seconds '{seconds}' in MM:SS format.",
                code="INVALID_TIMESTAMP",
                status_code=400,
            )
        return round(minutes * 60 + seconds, 3)

    hours, minutes, seconds = nums
    if minutes >= 60 or seconds >= 60:
        raise ValidationError(
            message=f"Invalid '{field_name}' minutes/seconds in HH:MM:SS format.",
            code="INVALID_TIMESTAMP",
            status_code=400,
        )
    return round(hours * 3600 + minutes * 60 + seconds, 3)


def validate_trim_range(start_seconds: float | None, end_seconds: float | None) -> tuple[float | None, float | None]:
    """Ensure optional trim start/end form a valid positive interval."""
    if start_seconds is not None and end_seconds is not None and end_seconds <= start_seconds:
        raise ValidationError(
            message="Trim 'end' timestamp must be greater than 'start' timestamp.",
            code="INVALID_TRIM_RANGE",
            status_code=400,
        )
    return start_seconds, end_seconds


def validate_job_id(job_id: str) -> str:
    """Validate job/batch ID format to prevent path traversal and malformed lookups."""
    cleaned = job_id.strip()
    if not _JOB_ID_RE.match(cleaned):
        raise ValidationError(
            message="Invalid ID format.",
            code="INVALID_JOB_ID",
            status_code=400,
        )
    return cleaned


def sanitize_filename(title: str, max_length: int = 120) -> str:
    """Create a filesystem- and HTTP-header-safe ASCII basename without extension."""
    ascii_title = title.encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", ascii_title)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ._-")
    if not cleaned:
        return "audio"
    return cleaned[:max_length].rstrip(" ._-") or "audio"


def format_bytes(num_bytes: int) -> str:
    """Format byte size into human-readable string (e.g., '8.5 MB')."""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    if num_bytes < 1024 * 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.1f} MB"
    return f"{num_bytes / (1024 * 1024 * 1024):.2f} GB"


def format_duration(seconds: int | float | None) -> str | None:
    """Format duration in seconds into MM:SS or HH:MM:SS."""
    if seconds is None or seconds < 0:
        return None
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"
