"""Media extraction, FFmpeg MP3 conversion, and FFprobe output verification."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import os
import re
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from app.config import Settings
from app.validators import format_bytes, format_duration

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[float], Awaitable[None] | None]

_YTDLP_PROGRESS_RE = re.compile(r"\[download\]\s+(\d+(?:\.\d+)?)%")
_MP3_SUPPORTED_SAMPLE_RATES = (32000, 44100, 48000)
AUDIO_FORMAT_SELECTOR = "bestaudio[acodec!=none]/bestaudio/best[acodec!=none]/best"


@dataclass
class MediaEngineError(Exception):
    """Structured operational error raised by yt-dlp / FFmpeg / FFprobe stages."""

    message: str
    code: str = "CONVERSION_FAILED"
    status_code: int = 500


@dataclass(frozen=True, slots=True)
class AudioStreamInfo:
    """Single audio format candidate reported by yt-dlp."""

    format_id: str
    ext: str
    acodec: str
    abr_kbps: float | None
    asr_hz: int | None
    channels: int | None
    filesize_bytes: int | None
    filesize: str | None
    audio_only: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class VideoInfo:
    """Extracted YouTube video and audio-stream metadata."""

    video_id: str
    title: str
    thumbnail: str | None
    channel: str
    channel_url: str | None
    duration_seconds: int | None
    duration: str | None
    webpage_url: str
    is_live: bool
    audio_streams: list[AudioStreamInfo]
    best_audio: dict[str, Any] | None
    used_cookies: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "video_id": self.video_id,
            "thumbnail": self.thumbnail,
            "channel": self.channel,
            "channel_url": self.channel_url,
            "duration_seconds": self.duration_seconds,
            "duration": self.duration,
            "webpage_url": self.webpage_url,
            "audio_info": {
                "best_available": self.best_audio,
                "available_streams_count": len(self.audio_streams),
                "streams": [stream.to_dict() for stream in self.audio_streams],
            },
        }


@dataclass(frozen=True, slots=True)
class ProbeAudioInfo:
    """Audio stream telemetry returned by ffprobe."""

    format_name: str
    codec: str
    bitrate_kbps: float | None
    sample_rate_hz: int | None
    channels: int | None
    duration_seconds: float | None
    filesize_bytes: int


@dataclass(frozen=True, slots=True)
class ConversionResult:
    """Verified MP3 output and honest source/encoded quality metadata."""

    output_path: Path
    filesize_bytes: int
    filesize: str
    source_audio: dict[str, Any]
    output_audio: dict[str, Any]


async def _maybe_call(cb: ProgressCallback | None, value: float) -> None:
    if cb is None:
        return
    res = cb(value)
    if asyncio.iscoroutine(res):
        await res


async def _terminate_process(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    with contextlib.suppress(ProcessLookupError):
        proc.terminate()
    try:
        await asyncio.wait_for(proc.wait(), timeout=2.0)
    except asyncio.TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        with contextlib.suppress(Exception):
            await proc.wait()


async def _read_stream(
    stream: asyncio.StreamReader | None,
    on_line: Callable[[str], Awaitable[None]] | None,
    max_lines: int = 2000,
) -> str:
    if stream is None:
        return ""
    if on_line is None:
        chunks: list[bytes] = []
        while True:
            chunk = await stream.read(65536)
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks).decode("utf-8", errors="replace")

    lines: list[str] = []
    buffer = ""
    while True:
        chunk = await stream.read(65536)
        if not chunk:
            break
        buffer += chunk.decode("utf-8", errors="replace")
        while "\n" in buffer or "\r" in buffer:
            idx_n = buffer.find("\n")
            idx_r = buffer.find("\r")
            if idx_n == -1:
                split_idx = idx_r
            elif idx_r == -1:
                split_idx = idx_n
            else:
                split_idx = min(idx_n, idx_r)
            line = buffer[:split_idx]
            buffer = buffer[split_idx + 1 :]
            if line:
                if len(lines) < max_lines:
                    lines.append(line)
                await on_line(line)
    if buffer:
        if len(lines) < max_lines:
            lines.append(buffer)
        await on_line(buffer)
    return "\n".join(lines)


async def run_subprocess(
    cmd: list[str],
    timeout_seconds: int,
    on_stdout_line: Callable[[str], Awaitable[None]] | None = None,
    on_stderr_line: Callable[[str], Awaitable[None]] | None = None,
    timeout_code: str = "TIMEOUT_ERROR",
    timeout_message: str = "Media processing timed out.",
) -> tuple[int, str, str]:
    """Execute a subprocess safely without a shell, enforcing a strict timeout."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise MediaEngineError(
            message=f"Required media binary '{cmd[0]}' was not found on the server.",
            code="DEPENDENCY_MISSING",
            status_code=500,
        ) from exc

    async def _collect() -> tuple[int, str, str]:
        stdout_text, stderr_text = await asyncio.gather(
            _read_stream(proc.stdout, on_stdout_line),
            _read_stream(proc.stderr, on_stderr_line),
        )
        rc = await proc.wait()
        return rc, stdout_text, stderr_text

    try:
        return await asyncio.wait_for(_collect(), timeout=timeout_seconds)
    except asyncio.TimeoutError as exc:
        await _terminate_process(proc)
        raise MediaEngineError(
            message=timeout_message,
            code=timeout_code,
            status_code=504,
        ) from exc
    except asyncio.CancelledError:
        await _terminate_process(proc)
        raise


def _extract_ytdlp_error_line(stderr: str) -> str | None:
    errors = [line.strip()[6:].strip() for line in stderr.splitlines() if line.strip().startswith("ERROR:")]
    if errors:
        return " | ".join(errors)
    for line in reversed(stderr.splitlines()):
        stripped = line.strip()
        if stripped:
            return stripped
    return None


def _classify_ytdlp_error(stderr: str, default_code: str) -> MediaEngineError:
    lower = stderr.lower()
    summary = _extract_ytdlp_error_line(stderr)
    if summary:
        logger.warning("yt-dlp failed (%s): %s", default_code, summary)
    if "file is larger than max-filesize" in lower or "max-filesize" in lower:
        return MediaEngineError(
            message="Source audio exceeds the maximum allowed file size limit.",
            code="FILE_TOO_LARGE",
            status_code=413,
        )
    if "is live" in lower or "live event will begin" in lower:
        return MediaEngineError(
            message="Live streams cannot be converted to MP3.",
            code="LIVE_STREAM_UNSUPPORTED",
            status_code=422,
        )
    if any(
        token in lower
        for token in (
            "sign in to confirm",
            "confirm you’re not a bot",
            "confirm you're not a bot",
            "confirm you are",
            "no video formats found",
            "cookies",
        )
    ):
        return MediaEngineError(
            message=(
                "YouTube requested bot verification or fresh authenticated cookies from this server IP. "
                "Export fresh Incognito cookies.txt to /etc/secrets/cookies.txt (or YTDLP_COOKIES_B64), "
                "or configure YTDLP_PROXY."
            ),
            code="UPSTREAM_VERIFICATION_REQUIRED",
            status_code=422,
        )
    if any(
        token in lower
        for token in (
            "requested format is not available",
            "content is not available on this app",
            "format is not available",
        )
    ):
        detail = f" ({summary[:200]})" if summary else ""
        return MediaEngineError(
            message=f"YouTube client/format restriction from this server{detail}.",
            code="UPSTREAM_FORMAT_UNAVAILABLE",
            status_code=502,
        )
    if any(
        token in lower
        for token in (
            "this video is unavailable",
            "video unavailable",
            "private video",
            "this video has been removed",
            "account associated with this video has been terminated",
            "this video is not available",
            "not available in your country",
            "copyright claim",
            "blocked it in your country",
        )
    ):
        return MediaEngineError(
            message="This YouTube video is unavailable, private, or restricted.",
            code="VIDEO_UNAVAILABLE",
            status_code=404,
        )
    if any(
        token in lower
        for token in (
            "failed to extract any player response",
            "unable to extract initial player response",
        )
    ):
        return MediaEngineError(
            message=(
                "YouTube blocked or returned an empty player response from this server IP. "
                "Provide fresh YouTube cookies (/etc/secrets/cookies.txt or YTDLP_COOKIES_B64) "
                "or YTDLP_PROXY."
            ),
            code="UPSTREAM_EXTRACTION_BLOCKED",
            status_code=502,
        )
    if any(token in lower for token in ("http error 429", "http error 403", "unable to download webpage", "timed out", "connection")):
        return MediaEngineError(
            message="Unable to reach upstream video service right now. Please try again later.",
            code="UPSTREAM_ERROR",
            status_code=502,
        )
    if summary:
        return MediaEngineError(
            message=f"Unable to process this video ({summary[:200]}).",
            code=default_code,
            status_code=422,
        )
    return MediaEngineError(
        message="Unable to process this video.",
        code=default_code,
        status_code=422,
    )


def _select_thumbnail(raw_info: dict[str, Any]) -> str | None:
    direct = raw_info.get("thumbnail")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()
    thumbnails = raw_info.get("thumbnails")
    if isinstance(thumbnails, list):
        for item in reversed(thumbnails):
            if isinstance(item, dict) and isinstance(item.get("url"), str) and item["url"].strip():
                return item["url"].strip()
    return None


def _extract_audio_streams(raw_formats: list[dict[str, Any]]) -> list[AudioStreamInfo]:
    streams: list[AudioStreamInfo] = []
    for fmt in raw_formats:
        acodec = fmt.get("acodec")
        if not acodec or acodec == "none":
            continue
        vcodec = fmt.get("vcodec")
        audio_only = (vcodec == "none") or (vcodec is None and fmt.get("resolution") == "audio only")
        abr_raw = fmt.get("abr") or fmt.get("tbr")
        abr_kbps = round(float(abr_raw), 1) if isinstance(abr_raw, (int, float)) and abr_raw > 0 else None
        asr_raw = fmt.get("asr")
        asr_hz = int(asr_raw) if isinstance(asr_raw, (int, float)) and asr_raw > 0 else None
        channels_raw = fmt.get("audio_channels")
        channels = int(channels_raw) if isinstance(channels_raw, (int, float)) and channels_raw > 0 else None
        size_raw = fmt.get("filesize") or fmt.get("filesize_approx")
        filesize_bytes = int(size_raw) if isinstance(size_raw, (int, float)) and size_raw > 0 else None

        streams.append(
            AudioStreamInfo(
                format_id=str(fmt.get("format_id", "")),
                ext=str(fmt.get("ext", "")),
                acodec=str(acodec),
                abr_kbps=abr_kbps,
                asr_hz=asr_hz,
                channels=channels,
                filesize_bytes=filesize_bytes,
                filesize=format_bytes(filesize_bytes) if filesize_bytes else None,
                audio_only=audio_only,
            )
        )

    streams.sort(
        key=lambda item: (
            1 if item.audio_only else 0,
            item.abr_kbps or 0.0,
            item.asr_hz or 0,
        ),
        reverse=True,
    )
    return streams


def _choose_target_sample_rate(source_hz: int | None) -> int:
    if source_hz in _MP3_SUPPORTED_SAMPLE_RATES:
        return int(source_hz)
    if source_hz is not None and source_hz > 44100:
        return 48000
    return 44100


def _has_cookie_entries(raw_bytes: bytes) -> bool:
    """Return True if raw Netscape cookie content has at least one non-comment cookie row."""
    for raw_line in raw_bytes.decode("utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if line and not line.startswith("#"):
            return True
    return False


def _should_retry_without_cookies(stderr: str, audio_streams_count: int = 0) -> bool:
    if audio_streams_count == 0:
        return True
    lower = stderr.lower()
    return any(
        token in lower
        for token in (
            "failed to extract any player response",
            "unable to extract initial player response",
            "requested format is not available",
            "content is not available on this app",
            "no video formats found",
            "sign in to confirm",
            "confirm you are",
            "confirm you're not a bot",
            "confirm you’re not a bot",
            "http error 403",
            "sabr",
        )
    )


class MediaEngine:
    """Async media engine powered by yt-dlp, FFmpeg, and FFprobe."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._runtime_cookies_file: Path | None = None
        self._runtime_cookies_count: int = 0
        self._tool_versions: dict[str, str | None] = {}

    def resolve_js_runtime(self) -> str | None:
        """Select JS challenge runtime (`deno` preferred, fallback to `node`)."""
        configured = (self.settings.ytdlp_js_runtime or "").strip()
        if configured.lower() in {"", "auto"}:
            for candidate in ("deno", "node"):
                if shutil.which(candidate):
                    return candidate
            return None
        runtime_bin = configured.split(":", 1)[0]
        if shutil.which(runtime_bin):
            return configured
        for candidate in ("deno", "node"):
            if shutil.which(candidate):
                return candidate
        return None

    def _write_writable_cookies(self, content: bytes) -> Path:
        target = self.settings.runtime_cookies_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        with contextlib.suppress(OSError):
            os.chmod(target, 0o600)
        return target

    @staticmethod
    def _count_cookie_entries(content: bytes) -> int:
        return sum(
            1
            for raw_line in content.decode("utf-8", errors="replace").splitlines()
            if raw_line.strip() and not raw_line.strip().startswith("#")
        )

    def prepare_runtime_config(self) -> None:
        """Resolve cookies from env/Render secrets/project cookies.txt into a writable path."""
        self._runtime_cookies_file = None
        self._runtime_cookies_count = 0

        if self.settings.ytdlp_cookies_b64:
            try:
                decoded = base64.b64decode(self.settings.ytdlp_cookies_b64.encode("ascii"), validate=True)
                count = self._count_cookie_entries(decoded)
                if count > 0:
                    self._runtime_cookies_file = self._write_writable_cookies(decoded)
                    self._runtime_cookies_count = count
                    logger.info("Loaded %d yt-dlp cookie(s) from YTDLP_COOKIES_B64", count)
                    return
                logger.warning("YTDLP_COOKIES_B64 contained no active cookie entries; ignoring.")
            except Exception as exc:
                logger.warning("Ignoring invalid YTDLP_COOKIES_B64 value: %s", exc)

        candidate_files: list[Path] = []
        if self.settings.ytdlp_cookies_file:
            candidate_files.append(Path(self.settings.ytdlp_cookies_file))
        candidate_files.extend(
            [
                Path("/etc/secrets/cookies.txt"),
                self.settings.project_root / "cookies.txt",
                self.settings.runtime_cookies_path,
            ]
        )

        for candidate in candidate_files:
            if not candidate.is_file():
                continue
            try:
                raw = candidate.read_bytes()
            except OSError:
                continue
            count = self._count_cookie_entries(raw)
            if count == 0:
                continue
            # Always mirror into STORAGE_DIR/cookies.txt so read-only Render Secret mounts work.
            if candidate.resolve() == self.settings.runtime_cookies_path.resolve():
                self._runtime_cookies_file = candidate
            else:
                self._runtime_cookies_file = self._write_writable_cookies(raw)
            self._runtime_cookies_count = count
            logger.info("Loaded %d yt-dlp cookie(s) from %s", count, candidate)
            return

    def tool_versions(self) -> dict[str, str | None]:
        return dict(self._tool_versions)

    async def log_startup_diagnostics(self) -> dict[str, str | None]:
        """Probe and log installed yt-dlp, JS runtime, and FFmpeg versions at startup."""
        versions: dict[str, str | None] = {
            "yt_dlp": None,
            "js_runtime": None,
            "ffmpeg": None,
        }

        async def _probe_first_line(cmd: list[str]) -> str | None:
            try:
                rc, out, err = await run_subprocess(cmd, timeout_seconds=10)
            except MediaEngineError:
                return None
            text = (out or err).strip()
            if rc != 0 or not text:
                return None
            return text.splitlines()[0].strip()

        if shutil.which(self.settings.ytdlp_bin):
            versions["yt_dlp"] = await _probe_first_line([self.settings.ytdlp_bin, "--version"])
        js_runtime = self.resolve_js_runtime()
        if js_runtime:
            runtime_bin = js_runtime.split(":", 1)[0]
            versions["js_runtime"] = await _probe_first_line([runtime_bin, "--version"])
        if shutil.which(self.settings.ffmpeg_bin):
            versions["ffmpeg"] = await _probe_first_line([self.settings.ffmpeg_bin, "-version"])

        self._tool_versions = versions
        logger.info(
            "MediaEngine diagnostics: yt-dlp=%s | js_runtime=%s (%s) | ffmpeg=%s | cookies=%s (%d)",
            versions["yt_dlp"],
            js_runtime,
            versions["js_runtime"],
            versions["ffmpeg"],
            self.cookies_configured(),
            self._runtime_cookies_count,
        )
        return versions

    def check_dependencies(self) -> dict[str, Any]:
        """Return availability of required media CLI tools and active JS runtime."""
        return {
            "ffmpeg": shutil.which(self.settings.ffmpeg_bin) is not None,
            "ffprobe": shutil.which(self.settings.ffprobe_bin) is not None,
            "yt_dlp": shutil.which(self.settings.ytdlp_bin) is not None,
            "js_runtime": self.resolve_js_runtime() is not None,
        }

    def cookies_configured(self) -> bool:
        return bool(self._runtime_cookies_file and self._runtime_cookies_file.is_file())

    def _base_ytdlp_args(
        self,
        extractor_args_override: str | None = None,
        include_cookies: bool = True,
    ) -> list[str]:
        args = [
            self.settings.ytdlp_bin,
            "--no-playlist",
            "--no-warnings",
            "--no-color",
        ]
        ffmpeg_resolved = shutil.which(self.settings.ffmpeg_bin)
        if ffmpeg_resolved:
            args.extend(["--ffmpeg-location", str(Path(ffmpeg_resolved).parent)])
        js_runtime = self.resolve_js_runtime()
        if js_runtime:
            args.extend(["--js-runtimes", js_runtime])
        if self.settings.ytdlp_proxy:
            args.extend(["--proxy", self.settings.ytdlp_proxy])
        if include_cookies and self._runtime_cookies_file and self._runtime_cookies_file.is_file():
            args.extend(["--cookies", str(self._runtime_cookies_file)])
        extractor_args = extractor_args_override or self.settings.ytdlp_extractor_args
        if extractor_args:
            args.extend(["--extractor-args", extractor_args])
        return args

    async def log_available_formats(self, canonical_url: str, include_cookies: bool = True) -> str:
        """Run `yt-dlp --list-formats` and log available streams for diagnostics."""
        cmd = [
            *self._base_ytdlp_args(include_cookies=include_cookies),
            "--list-formats",
            canonical_url,
        ]
        try:
            rc, stdout_text, stderr_text = await run_subprocess(
                cmd,
                timeout_seconds=min(45, self.settings.info_timeout_seconds),
                timeout_code="EXTRACTION_TIMEOUT",
                timeout_message="Timed out while listing available formats.",
            )
        except MediaEngineError as exc:
            logger.warning("yt-dlp --list-formats failed (cookies=%s): %s", include_cookies, exc.message)
            return ""
        output = "\n".join(part for part in (stdout_text.strip(), stderr_text.strip()) if part)
        if output:
            logger.warning(
                "yt-dlp --list-formats (cookies=%s, rc=%s):\n%s",
                include_cookies,
                rc,
                output[:6000],
            )
        return output

    async def extract_info(self, canonical_url: str, info_json_path: Path | None = None) -> VideoInfo:
        """Fetch YouTube video metadata and available audio streams without downloading."""
        def _build_cmd(include_cookies: bool = True) -> list[str]:
            return [
                *self._base_ytdlp_args(include_cookies=include_cookies),
                "--format",
                AUDIO_FORMAT_SELECTOR,
                "--ignore-no-formats-error",
                "--dump-single-json",
                "--skip-download",
                canonical_url,
            ]

        async def _attempt_extract(include_cookies: bool) -> tuple[int, dict[str, Any] | None, str, str]:
            rc, stdout_text, stderr_text = await run_subprocess(
                _build_cmd(include_cookies=include_cookies),
                timeout_seconds=self.settings.info_timeout_seconds,
                timeout_code="EXTRACTION_TIMEOUT",
                timeout_message="Timed out while fetching video metadata.",
            )
            if rc != 0:
                return rc, None, stdout_text, stderr_text
            try:
                parsed = json.loads(stdout_text)
            except json.JSONDecodeError:
                return 1, None, stdout_text, f"{stderr_text}\nERROR: Invalid JSON metadata returned by yt-dlp.".strip()
            return 0, parsed, stdout_text, stderr_text

        used_cookies = self.cookies_configured()
        rc, raw, stdout_text, stderr_text = await _attempt_extract(include_cookies=used_cookies)
        streams = _extract_audio_streams(raw.get("formats") or []) if raw is not None else []

        if rc != 0 or not streams:
            await self.log_available_formats(canonical_url, include_cookies=used_cookies)

        # If cookie-authenticated extraction returned no usable audio formats or hit client/SABR restriction,
        # retry once with yt-dlp's built-in unauthenticated defaults (without hardcoding player_client).
        if used_cookies and (rc != 0 or not streams) and _should_retry_without_cookies(stderr_text, len(streams)):
            logger.warning(
                "Cookie-enabled yt-dlp extraction yielded rc=%s audio_streams=%d (%s); retrying without cookies.",
                rc,
                len(streams),
                _extract_ytdlp_error_line(stderr_text) or "no playable audio streams",
            )
            used_cookies = False
            retry_rc, retry_raw, retry_stdout, retry_stderr = await _attempt_extract(include_cookies=False)
            retry_streams = _extract_audio_streams(retry_raw.get("formats") or []) if retry_raw is not None else []
            if retry_rc == 0 and retry_streams:
                rc, raw, stdout_text, stderr_text, streams = (
                    retry_rc,
                    retry_raw,
                    retry_stdout,
                    retry_stderr,
                    retry_streams,
                )
            else:
                await self.log_available_formats(canonical_url, include_cookies=False)
                if retry_stderr.strip():
                    stderr_text = f"{stderr_text}\n{retry_stderr}".strip()
                if retry_raw is not None and not raw:
                    raw = retry_raw

        if rc != 0:
            raise _classify_ytdlp_error(stderr_text, default_code="EXTRACTION_FAILED")

        assert raw is not None
        is_live = bool(raw.get("is_live"))
        if is_live:
            raise MediaEngineError(
                message="Live streams cannot be converted to MP3.",
                code="LIVE_STREAM_UNSUPPORTED",
                status_code=422,
            )

        if not streams:
            raw_ids = [str(f.get("format_id", "")) for f in (raw.get("formats") or []) if f.get("format_id")]
            logger.warning(
                "No playable audio streams extracted for %s (raw_formats=%s, stderr=%s)",
                canonical_url,
                raw_ids,
                _extract_ytdlp_error_line(stderr_text),
            )
            if stderr_text.strip():
                raise _classify_ytdlp_error(stderr_text, default_code="UPSTREAM_FORMAT_UNAVAILABLE")
            raise MediaEngineError(
                message=(
                    f"No playable audio stream was returned by YouTube (formats seen: {', '.join(raw_ids) or 'none'})."
                ),
                code="UPSTREAM_FORMAT_UNAVAILABLE",
                status_code=502,
            )

        if self.settings.ytdlp_debug_formats:
            await self.log_available_formats(canonical_url, include_cookies=used_cookies)

        if info_json_path is not None:
            info_json_path.parent.mkdir(parents=True, exist_ok=True)
            info_json_path.write_text(stdout_text, encoding="utf-8")

        duration_raw = raw.get("duration")
        duration_seconds = int(round(float(duration_raw))) if isinstance(duration_raw, (int, float)) else None
        if (
            self.settings.max_duration_seconds > 0
            and duration_seconds is not None
            and duration_seconds > self.settings.max_duration_seconds
        ):
            raise MediaEngineError(
                message=(
                    f"Video duration ({duration_seconds}s) exceeds maximum allowed limit "
                    f"of {self.settings.max_duration_seconds}s."
                ),
                code="DURATION_EXCEEDED",
                status_code=422,
            )

        best = streams[0]
        best_audio = {
            "format_id": best.format_id,
            "codec": best.acodec,
            "ext": best.ext,
            "bitrate_kbps": best.abr_kbps,
            "sample_rate_hz": best.asr_hz,
            "channels": best.channels,
            "filesize": best.filesize,
            "audio_only": best.audio_only,
        }

        return VideoInfo(
            video_id=str(raw.get("id") or ""),
            title=str(raw.get("title") or "Untitled Video"),
            thumbnail=_select_thumbnail(raw),
            channel=str(raw.get("channel") or raw.get("uploader") or "Unknown Channel"),
            channel_url=raw.get("channel_url") or raw.get("uploader_url"),
            duration_seconds=duration_seconds,
            duration=format_duration(duration_seconds),
            webpage_url=str(raw.get("webpage_url") or canonical_url),
            is_live=is_live,
            audio_streams=streams,
            best_audio=best_audio,
            used_cookies=used_cookies,
        )

    async def download_audio(
        self,
        canonical_url: str,
        work_dir: Path,
        on_progress: ProgressCallback | None = None,
        info_json_path: Path | None = None,
        include_cookies: bool = True,
    ) -> tuple[Path, ProbeAudioInfo]:
        """Download best available source audio into `work_dir` and probe it."""
        work_dir.mkdir(parents=True, exist_ok=True)
        output_template = str(work_dir / "source.%(ext)s")

        def _build_download_cmd(use_info_json: bool, use_cookies: bool) -> list[str]:
            cmd = [
                *self._base_ytdlp_args(include_cookies=use_cookies),
                "--newline",
                "--progress",
                "--retries",
                "5",
                "--fragment-retries",
                "5",
                "--extractor-retries",
                "3",
                "--format",
                AUDIO_FORMAT_SELECTOR,
                "--max-filesize",
                f"{self.settings.max_source_size_mb}M",
                "-o",
                output_template,
            ]
            if use_info_json and info_json_path is not None and info_json_path.is_file():
                cmd.extend(["--load-info-json", str(info_json_path)])
            else:
                cmd.append(canonical_url)
            return cmd

        async def _handle_line(line: str) -> None:
            match = _YTDLP_PROGRESS_RE.search(line)
            if match:
                await _maybe_call(on_progress, min(100.0, max(0.0, float(match.group(1)))))

        use_cached_info = info_json_path is not None and info_json_path.is_file()
        rc, _stdout, stderr_text = await run_subprocess(
            _build_download_cmd(use_cached_info, include_cookies),
            timeout_seconds=self.settings.download_timeout_seconds,
            on_stdout_line=_handle_line,
            on_stderr_line=_handle_line,
            timeout_code="DOWNLOAD_TIMEOUT",
            timeout_message="Timed out while downloading source audio.",
        )

        if rc != 0 and (use_cached_info or (include_cookies and self.cookies_configured())):
            logger.warning("Primary yt-dlp download failed: %s", _extract_ytdlp_error_line(stderr_text) or "unknown")
            await self.log_available_formats(canonical_url, include_cookies=include_cookies)
            retry_with_cookies = False if (include_cookies and _should_retry_without_cookies(stderr_text, 0)) else include_cookies
            logger.info("Retrying fresh download for %s (cookies=%s)", canonical_url, retry_with_cookies)
            for partial in work_dir.glob("source.*"):
                with contextlib.suppress(OSError):
                    partial.unlink(missing_ok=True)
            rc, _stdout, retry_stderr = await run_subprocess(
                _build_download_cmd(False, retry_with_cookies),
                timeout_seconds=self.settings.download_timeout_seconds,
                on_stdout_line=_handle_line,
                on_stderr_line=_handle_line,
                timeout_code="DOWNLOAD_TIMEOUT",
                timeout_message="Timed out while downloading source audio.",
            )
            if rc != 0 and retry_stderr.strip():
                stderr_text = f"{stderr_text}\n{retry_stderr}".strip()

        if rc != 0:
            await self.log_available_formats(canonical_url, include_cookies=False)
            raise _classify_ytdlp_error(stderr_text, default_code="DOWNLOAD_FAILED")

        candidates = [
            path
            for path in work_dir.iterdir()
            if path.is_file() and not path.name.endswith((".part", ".ytdl", ".temp", ".json"))
        ]
        if not candidates:
            raise MediaEngineError(
                message="Audio download produced no output file.",
                code="DOWNLOAD_FAILED",
                status_code=500,
            )

        source_path = max(candidates, key=lambda p: p.stat().st_size)
        size_bytes = source_path.stat().st_size
        max_source_bytes = self.settings.max_source_size_mb * 1024 * 1024
        if size_bytes <= 0:
            raise MediaEngineError(
                message="Downloaded audio file is empty.",
                code="DOWNLOAD_FAILED",
                status_code=500,
            )
        if size_bytes > max_source_bytes:
            raise MediaEngineError(
                message=f"Downloaded audio exceeds maximum size of {self.settings.max_source_size_mb} MB.",
                code="FILE_TOO_LARGE",
                status_code=413,
            )

        probe = await self.probe_audio(source_path)
        await _maybe_call(on_progress, 100.0)
        return source_path, probe

    async def probe_audio(self, file_path: Path) -> ProbeAudioInfo:
        """Inspect an audio/media file with ffprobe and extract stream details."""
        if not file_path.is_file() or file_path.stat().st_size <= 0:
            raise MediaEngineError(
                message="Audio file is missing or empty.",
                code="VERIFICATION_FAILED",
                status_code=500,
            )

        cmd = [
            self.settings.ffprobe_bin,
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(file_path),
        ]
        rc, stdout_text, _stderr = await run_subprocess(
            cmd,
            timeout_seconds=20,
            timeout_code="VERIFICATION_TIMEOUT",
            timeout_message="Timed out while inspecting audio file.",
        )
        if rc != 0:
            raise MediaEngineError(
                message="Unable to inspect audio file with ffprobe.",
                code="VERIFICATION_FAILED",
                status_code=500,
            )

        try:
            data = json.loads(stdout_text)
        except json.JSONDecodeError as exc:
            raise MediaEngineError(
                message="Invalid ffprobe output.",
                code="VERIFICATION_FAILED",
                status_code=500,
            ) from exc

        fmt = data.get("format") or {}
        streams = data.get("streams") or []
        audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
        if audio_stream is None:
            raise MediaEngineError(
                message="No audio stream found in media file.",
                code="VERIFICATION_FAILED",
                status_code=422,
            )

        raw_bitrate = audio_stream.get("bit_rate") or fmt.get("bit_rate")
        bitrate_kbps = round(float(raw_bitrate) / 1000.0, 1) if raw_bitrate else None
        raw_sr = audio_stream.get("sample_rate")
        sample_rate_hz = int(raw_sr) if raw_sr else None
        raw_channels = audio_stream.get("channels")
        channels = int(raw_channels) if raw_channels else None
        raw_duration = audio_stream.get("duration") or fmt.get("duration")
        duration_seconds = float(raw_duration) if raw_duration else None
        filesize_bytes = int(fmt.get("size") or file_path.stat().st_size)

        return ProbeAudioInfo(
            format_name=str(fmt.get("format_name") or ""),
            codec=str(audio_stream.get("codec_name") or "unknown"),
            bitrate_kbps=bitrate_kbps,
            sample_rate_hz=sample_rate_hz,
            channels=channels,
            duration_seconds=duration_seconds,
            filesize_bytes=filesize_bytes,
        )

    async def verify_mp3(self, mp3_path: Path, expected_bitrate_kbps: int) -> ProbeAudioInfo:
        """Verify that `mp3_path` is a real, non-empty, playable MP3 at expected bitrate."""
        probe = await self.probe_audio(mp3_path)
        max_output_bytes = self.settings.max_output_size_mb * 1024 * 1024
        if probe.filesize_bytes <= 0 or probe.filesize_bytes > max_output_bytes:
            raise MediaEngineError(
                message="Converted MP3 failed file-size validation.",
                code="FILE_TOO_LARGE" if probe.filesize_bytes > max_output_bytes else "VERIFICATION_FAILED",
                status_code=413 if probe.filesize_bytes > max_output_bytes else 500,
            )
        if "mp3" not in probe.format_name.lower() or probe.codec.lower() != "mp3":
            raise MediaEngineError(
                message="Output verification failed: file is not a valid MP3 stream.",
                code="VERIFICATION_FAILED",
                status_code=500,
            )
        if probe.duration_seconds is None or probe.duration_seconds <= 0:
            raise MediaEngineError(
                message="Output verification failed: converted MP3 has zero duration.",
                code="VERIFICATION_FAILED",
                status_code=500,
            )
        if probe.bitrate_kbps is not None and probe.duration_seconds >= 2.0:
            tolerance = expected_bitrate_kbps * 0.25
            if abs(probe.bitrate_kbps - expected_bitrate_kbps) > tolerance:
                raise MediaEngineError(
                    message=(
                        f"Output verification failed: expected ~{expected_bitrate_kbps}kbps MP3, "
                        f"got {probe.bitrate_kbps}kbps."
                    ),
                    code="VERIFICATION_FAILED",
                    status_code=500,
                )

        # Decode-check the opening segment to verify audio frames are genuinely playable.
        decode_cmd = [
            self.settings.ffmpeg_bin,
            "-v",
            "error",
            "-t",
            "10",
            "-i",
            str(mp3_path),
            "-f",
            "null",
            "-",
        ]
        rc, _stdout, stderr_text = await run_subprocess(
            decode_cmd,
            timeout_seconds=30,
            timeout_code="VERIFICATION_TIMEOUT",
            timeout_message="Timed out while verifying playable MP3 frames.",
        )
        if rc != 0:
            raise MediaEngineError(
                message=f"Output verification failed: MP3 stream decode error ({stderr_text.strip() or 'exit non-zero'}).",
                code="VERIFICATION_FAILED",
                status_code=500,
            )
        return probe

    async def convert_to_mp3(
        self,
        source_path: Path,
        output_path: Path,
        bitrate_kbps: int,
        metadata: dict[str, str],
        source_probe: ProbeAudioInfo | None = None,
        on_progress: ProgressCallback | None = None,
        trim_start: float | None = None,
        trim_end: float | None = None,
        normalize: bool = False,
    ) -> ConversionResult:
        """Encode `source_path` to verified MP3 at `bitrate_kbps` using libmp3lame."""
        probe = source_probe or await self.probe_audio(source_path)
        if (
            self.settings.max_duration_seconds > 0
            and probe.duration_seconds is not None
            and probe.duration_seconds > self.settings.max_duration_seconds
        ):
            raise MediaEngineError(
                message=(
                    f"Audio duration ({int(probe.duration_seconds)}s) exceeds maximum limit "
                    f"of {self.settings.max_duration_seconds}s."
                ),
                code="DURATION_EXCEEDED",
                status_code=422,
            )

        if trim_start is not None and probe.duration_seconds is not None and trim_start >= probe.duration_seconds:
            raise MediaEngineError(
                message=(
                    f"Trim start ({trim_start}s) must be less than audio duration "
                    f"({probe.duration_seconds:.1f}s)."
                ),
                code="INVALID_TRIM_RANGE",
                status_code=400,
            )

        effective_end = trim_end
        if effective_end is not None and probe.duration_seconds is not None:
            effective_end = min(effective_end, probe.duration_seconds)
            if trim_start is not None and effective_end <= trim_start:
                raise MediaEngineError(
                    message="Trim end timestamp must exceed start timestamp within audio duration.",
                    code="INVALID_TRIM_RANGE",
                    status_code=400,
                )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        staging_path = output_path.with_name(f".{output_path.stem}.part.mp3")
        sample_rate = _choose_target_sample_rate(probe.sample_rate_hz)

        cmd = [
            self.settings.ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(source_path),
        ]
        if trim_start is not None:
            cmd.extend(["-ss", f"{trim_start:.3f}"])
        if effective_end is not None:
            cmd.extend(["-to", f"{effective_end:.3f}"])
        cmd.extend(["-vn", "-sn", "-dn"])
        if normalize:
            cmd.extend(["-af", "loudnorm=I=-14:TP=-1.5:LRA=11"])
        cmd.extend(
            [
                "-codec:a",
                "libmp3lame",
                "-b:a",
                f"{bitrate_kbps}k",
                "-ar",
                str(sample_rate),
                "-id3v2_version",
                "3",
                "-metadata",
                f"title={metadata.get('title', '').replace(chr(13), ' ').replace(chr(10), ' ')}",
                "-metadata",
                f"artist={metadata.get('artist', '').replace(chr(13), ' ').replace(chr(10), ' ')}",
                "-metadata",
                f"comment={metadata.get('comment', '').replace(chr(13), ' ').replace(chr(10), ' ')}",
                "-progress",
                "pipe:1",
                "-nostats",
                str(staging_path),
            ]
        )

        expected_duration = probe.duration_seconds or 0.0
        if expected_duration > 0:
            start_off = trim_start or 0.0
            end_off = effective_end if effective_end is not None else expected_duration
            expected_duration = max(0.5, end_off - start_off)
        total_us = expected_duration * 1_000_000.0

        async def _handle_progress(line: str) -> None:
            if total_us <= 0:
                return
            if line.startswith("out_time_us="):
                raw_val = line.split("=", 1)[1].strip()
                if raw_val.isdigit():
                    pct = min(99.0, max(0.0, (int(raw_val) / total_us) * 100.0))
                    await _maybe_call(on_progress, pct)
            elif line == "progress=end":
                await _maybe_call(on_progress, 100.0)

        try:
            rc, _stdout, stderr_text = await run_subprocess(
                cmd,
                timeout_seconds=self.settings.convert_timeout_seconds,
                on_stdout_line=_handle_progress,
                timeout_code="CONVERSION_TIMEOUT",
                timeout_message="Timed out while converting audio to MP3.",
            )
            if rc != 0:
                raise MediaEngineError(
                    message=f"FFmpeg MP3 encoding failed: {stderr_text.strip() or 'unknown error'}",
                    code="CONVERSION_FAILED",
                    status_code=500,
                )

            output_probe = await self.verify_mp3(staging_path, expected_bitrate_kbps=bitrate_kbps)
            os.replace(staging_path, output_path)
        except Exception:
            with contextlib.suppress(OSError):
                staging_path.unlink(missing_ok=True)
            raise

        source_kbps = probe.bitrate_kbps
        if source_kbps is not None and source_kbps < bitrate_kbps:
            quality_note = (
                f"Source stream is {source_kbps:.1f} kbps {probe.codec}; "
                f"encoded as {bitrate_kbps}kbps MP3 without claiming higher source quality."
            )
        elif source_kbps is not None:
            quality_note = f"Source stream is {source_kbps:.1f} kbps {probe.codec}; encoded as {bitrate_kbps}kbps MP3."
        else:
            quality_note = f"Source stream codec is {probe.codec}; encoded as {bitrate_kbps}kbps MP3."

        return ConversionResult(
            output_path=output_path,
            filesize_bytes=output_probe.filesize_bytes,
            filesize=format_bytes(output_probe.filesize_bytes),
            source_audio={
                "codec": probe.codec,
                "bitrate_kbps": probe.bitrate_kbps,
                "sample_rate_hz": probe.sample_rate_hz,
                "channels": probe.channels,
                "quality_note": quality_note,
            },
            output_audio={
                "format": "mp3",
                "codec": output_probe.codec,
                "bitrate_kbps": output_probe.bitrate_kbps,
                "target_bitrate_kbps": bitrate_kbps,
                "sample_rate_hz": output_probe.sample_rate_hz,
                "channels": output_probe.channels,
                "duration_seconds": round(output_probe.duration_seconds, 2)
                if output_probe.duration_seconds
                else None,
                "trimmed": trim_start is not None or effective_end is not None,
                "trim_start": trim_start,
                "trim_end": effective_end,
                "normalized": normalize,
            },
        )
