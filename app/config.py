"""Application configuration loaded from environment variables and optional .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - optional fallback if python-dotenv is absent
    load_dotenv = None


def _load_env_file(env_path: Path) -> None:
    """Load key=value pairs from .env without overriding already-set env vars."""
    if not env_path.is_file():
        return
    if load_dotenv is not None:
        load_dotenv(dotenv_path=env_path, override=False)
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def _env_int(name: str, default: int, minimum: int = 0) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        parsed = int(raw.strip())
    except ValueError as exc:
        raise ValueError(f"Environment variable {name} must be an integer, got {raw!r}") from exc
    if parsed < minimum:
        raise ValueError(f"Environment variable {name} must be >= {minimum}, got {parsed}")
    return parsed


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"Environment variable {name} must be boolean, got {raw!r}")


def _env_list(name: str, default: list[str]) -> list[str]:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return list(default)
    return [item.strip() for item in raw.split(",") if item.strip()]


@dataclass(frozen=True, slots=True)
class Settings:
    """Runtime settings for the YouTube-to-MP3 API."""

    project_root: Path
    host: str = "0.0.0.0"
    port: int = 8000
    public_base_url: str | None = None
    storage_dir: Path = field(default_factory=lambda: Path("storage"))
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"
    ytdlp_bin: str = "yt-dlp"
    ytdlp_cookies_file: str | None = None
    ytdlp_cookies_b64: str | None = None
    ytdlp_proxy: str | None = None
    ytdlp_js_runtime: str = "auto"
    ytdlp_extractor_args: str | None = None
    ytdlp_debug_formats: bool = False

    # Concurrency & capacity
    max_concurrent_jobs: int = 3
    max_queue_size: int = 25
    max_batch_size: int = 10

    # Timeouts (seconds)
    info_timeout_seconds: int = 90
    download_timeout_seconds: int = 300
    convert_timeout_seconds: int = 300
    sync_wait_timeout_seconds: int = 360

    # Validation & size limits
    max_duration_seconds: int = 3600
    max_source_size_mb: int = 250
    max_output_size_mb: int = 200

    # Persistent Render storage, caching & LRU cleanup
    max_storage_mb: int = 8192
    file_ttl_seconds: int = 0
    job_ttl_seconds: int = 604800
    cleanup_interval_seconds: int = 60
    enable_cache: bool = True

    # Optional API key security (empty = open API)
    api_keys: list[str] = field(default_factory=list)

    # Rate limiting
    rate_limit_enabled: bool = True
    rate_limit_window_seconds: int = 60
    rate_limit_convert_requests: int = 15
    rate_limit_info_requests: int = 40
    rate_limit_general_requests: int = 180
    trust_proxy: bool = True

    # HTTP / logging
    cors_origins: list[str] = field(default_factory=lambda: ["*"])
    log_level: str = "INFO"

    @property
    def temp_dir(self) -> Path:
        return self.storage_dir / "tmp"

    @property
    def output_dir(self) -> Path:
        return self.storage_dir / "mp3"

    @property
    def db_path(self) -> Path:
        return self.storage_dir / "jobs.db"

    @property
    def runtime_cookies_path(self) -> Path:
        return self.storage_dir / "cookies.txt"

    def ensure_directories(self) -> None:
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)


def load_settings(project_root: Path | None = None) -> Settings:
    """Build Settings from environment variables and <project_root>/.env."""
    root = (project_root or Path(__file__).resolve().parent.parent).resolve()
    _load_env_file(root / ".env")

    raw_storage = os.getenv("STORAGE_DIR", "").strip()
    storage_dir = Path(raw_storage).expanduser() if raw_storage else (root / "storage")
    if not storage_dir.is_absolute():
        storage_dir = (root / storage_dir).resolve()

    cookies_raw = os.getenv("YTDLP_COOKIES_FILE", "").strip()
    cookies_file = str(Path(cookies_raw).expanduser()) if cookies_raw else None
    cookies_b64 = os.getenv("YTDLP_COOKIES_B64", "").strip() or None
    proxy_raw = os.getenv("YTDLP_PROXY", "").strip() or None
    extractor_args_raw = os.getenv("YTDLP_EXTRACTOR_ARGS", "").strip() or None

    raw_public_url = (os.getenv("PUBLIC_BASE_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
    public_base_url = raw_public_url or None

    return Settings(
        project_root=root,
        host=os.getenv("HOST", "0.0.0.0").strip() or "0.0.0.0",
        port=_env_int("PORT", 8000, minimum=1),
        public_base_url=public_base_url,
        storage_dir=storage_dir,
        ffmpeg_bin=os.getenv("FFMPEG_BIN", "ffmpeg").strip() or "ffmpeg",
        ffprobe_bin=os.getenv("FFPROBE_BIN", "ffprobe").strip() or "ffprobe",
        ytdlp_bin=os.getenv("YTDLP_BIN", "yt-dlp").strip() or "yt-dlp",
        ytdlp_cookies_file=cookies_file,
        ytdlp_cookies_b64=cookies_b64,
        ytdlp_proxy=proxy_raw,
        ytdlp_js_runtime=(os.getenv("YTDLP_JS_RUNTIME", "auto").strip() or "auto"),
        ytdlp_extractor_args=extractor_args_raw,
        ytdlp_debug_formats=_env_bool("YTDLP_DEBUG_FORMATS", False),
        max_concurrent_jobs=_env_int("MAX_CONCURRENT_JOBS", 3, minimum=1),
        max_queue_size=_env_int("MAX_QUEUE_SIZE", 25, minimum=1),
        max_batch_size=_env_int("MAX_BATCH_SIZE", 10, minimum=1),
        info_timeout_seconds=_env_int("INFO_TIMEOUT_SECONDS", 90, minimum=5),
        download_timeout_seconds=_env_int("DOWNLOAD_TIMEOUT_SECONDS", 300, minimum=10),
        convert_timeout_seconds=_env_int("CONVERT_TIMEOUT_SECONDS", 300, minimum=10),
        sync_wait_timeout_seconds=_env_int("SYNC_WAIT_TIMEOUT_SECONDS", 360, minimum=5),
        max_duration_seconds=_env_int("MAX_DURATION_SECONDS", 3600, minimum=0),
        max_source_size_mb=_env_int("MAX_SOURCE_SIZE_MB", 250, minimum=1),
        max_output_size_mb=_env_int("MAX_OUTPUT_SIZE_MB", 200, minimum=1),
        max_storage_mb=_env_int("MAX_STORAGE_MB", 8192, minimum=10),
        file_ttl_seconds=_env_int("FILE_TTL_SECONDS", 0, minimum=0),
        job_ttl_seconds=_env_int("JOB_TTL_SECONDS", 604800, minimum=0),
        cleanup_interval_seconds=_env_int("CLEANUP_INTERVAL_SECONDS", 60, minimum=1),
        enable_cache=_env_bool("ENABLE_CACHE", True),
        api_keys=_env_list("API_KEYS", []),
        rate_limit_enabled=_env_bool("RATE_LIMIT_ENABLED", True),
        rate_limit_window_seconds=_env_int("RATE_LIMIT_WINDOW_SECONDS", 60, minimum=1),
        rate_limit_convert_requests=_env_int("RATE_LIMIT_CONVERT_REQUESTS", 15, minimum=1),
        rate_limit_info_requests=_env_int("RATE_LIMIT_INFO_REQUESTS", 40, minimum=1),
        rate_limit_general_requests=_env_int("RATE_LIMIT_GENERAL_REQUESTS", 180, minimum=1),
        trust_proxy=_env_bool("TRUST_PROXY", True),
        cors_origins=_env_list("CORS_ORIGINS", ["*"]),
        log_level=(os.getenv("LOG_LEVEL", "INFO").strip() or "INFO").upper(),
    )
