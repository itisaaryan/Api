"""Integration tests using real FFmpeg and FFprobe binaries."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest

from app.config import Settings
from app.media_engine import MediaEngine, MediaEngineError, run_subprocess


def _synthesize_wav(path: Path, duration_s: float = 2.0, sample_rate: int = 48000) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:sample_rate={sample_rate}:duration={duration_s}",
            "-ac",
            "2",
            str(path),
        ],
        check=True,
    )


def _synthesize_low_bitrate_aac(path: Path, duration_s: float = 2.0) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=523.25:sample_rate=44100:duration={duration_s}",
            "-ac",
            "2",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            str(path),
        ],
        check=True,
    )


@pytest.mark.parametrize("bitrate", [320, 256, 192, 128])
def test_real_ffmpeg_mp3_encoding_all_bitrates(tmp_path: Path, bitrate: int) -> None:
    assert shutil.which("ffmpeg") and shutil.which("ffprobe")
    settings = Settings(project_root=tmp_path, storage_dir=tmp_path / "storage")
    settings.ensure_directories()
    engine = MediaEngine(settings)

    source_wav = tmp_path / "input.wav"
    output_mp3 = tmp_path / f"out_{bitrate}.mp3"
    _synthesize_wav(source_wav, duration_s=2.0, sample_rate=48000)

    progress_updates: list[float] = []

    async def _run():
        return await engine.convert_to_mp3(
            source_path=source_wav,
            output_path=output_mp3,
            bitrate_kbps=bitrate,
            metadata={"title": "Test Tone", "artist": "Unit Test", "comment": "Test"},
            on_progress=progress_updates.append,
        )

    result = asyncio.run(_run())
    assert result.output_path.is_file()
    assert result.filesize_bytes > 0
    assert result.output_audio["format"] == "mp3"
    assert result.output_audio["codec"] == "mp3"
    assert result.output_audio["target_bitrate_kbps"] == bitrate
    assert abs(result.output_audio["bitrate_kbps"] - bitrate) <= bitrate * 0.1
    assert result.output_audio["sample_rate_hz"] == 48000
    assert progress_updates and progress_updates[-1] == 100.0


def test_source_quality_honesty_when_source_lower_than_320(tmp_path: Path) -> None:
    settings = Settings(project_root=tmp_path, storage_dir=tmp_path / "storage")
    settings.ensure_directories()
    engine = MediaEngine(settings)

    low_aac = tmp_path / "low_source.m4a"
    out_mp3 = tmp_path / "converted_320.mp3"
    _synthesize_low_bitrate_aac(low_aac, duration_s=2.0)

    result = asyncio.run(
        engine.convert_to_mp3(
            source_path=low_aac,
            output_path=out_mp3,
            bitrate_kbps=320,
            metadata={"title": "Low Bitrate Source", "artist": "Tester"},
        )
    )

    assert result.source_audio["bitrate_kbps"] is not None
    assert result.source_audio["bitrate_kbps"] < 200
    assert "without claiming higher source quality" in result.source_audio["quality_note"]
    assert abs(result.output_audio["bitrate_kbps"] - 320.0) <= 20.0


def test_verify_mp3_rejects_corrupt_or_empty_file(tmp_path: Path) -> None:
    settings = Settings(project_root=tmp_path, storage_dir=tmp_path / "storage")
    engine = MediaEngine(settings)

    empty_file = tmp_path / "empty.mp3"
    empty_file.write_bytes(b"")
    with pytest.raises(MediaEngineError):
        asyncio.run(engine.verify_mp3(empty_file, expected_bitrate_kbps=320))

    garbage_file = tmp_path / "garbage.mp3"
    garbage_file.write_bytes(b"not actually an mp3 audio stream" * 20)
    with pytest.raises(MediaEngineError):
        asyncio.run(engine.verify_mp3(garbage_file, expected_bitrate_kbps=320))


def test_subprocess_timeout_terminates_cleanly() -> None:
    async def _run() -> None:
        with pytest.raises(MediaEngineError) as exc_info:
            await run_subprocess(
                ["python3", "-c", "import time; time.sleep(10)"],
                timeout_seconds=1,
                timeout_code="TIMEOUT_ERROR",
                timeout_message="Timed out test subprocess",
            )
        assert exc_info.value.status_code == 504
        assert exc_info.value.code == "TIMEOUT_ERROR"

    asyncio.run(_run())


def test_prepare_runtime_config_reads_project_cookies_and_ignores_comments(tmp_path: Path) -> None:
    settings = Settings(project_root=tmp_path, storage_dir=tmp_path / "storage")
    settings.ensure_directories()

    # Comment-only template must be ignored
    project_cookies = tmp_path / "cookies.txt"
    project_cookies.write_text("# Netscape HTTP Cookie File\n# empty template\n", encoding="utf-8")
    engine = MediaEngine(settings)
    engine.prepare_runtime_config()
    assert engine.cookies_configured() is False

    # Real cookie row is mirrored into writable runtime path
    real_cookie = "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t1799999999\tPREF\ttz=UTC\n"
    project_cookies.write_text(real_cookie, encoding="utf-8")
    engine.prepare_runtime_config()
    assert engine.cookies_configured() is True
    assert settings.runtime_cookies_path.read_text(encoding="utf-8") == real_cookie
    assert "--cookies" in engine._base_ytdlp_args()


def test_resolve_js_runtime_and_player_response_error_and_retry(tmp_path: Path, monkeypatch) -> None:
    import json
    from app import media_engine as me_mod

    settings = Settings(project_root=tmp_path, storage_dir=tmp_path / "storage", ytdlp_js_runtime="auto")
    engine = MediaEngine(settings)
    assert engine.resolve_js_runtime() in {"deno", "node", None}

    err = me_mod._classify_ytdlp_error(
        "ERROR: [youtube] jNQXAC9IVRw: Failed to extract any player response",
        default_code="EXTRACTION_FAILED",
    )
    assert err.code == "UPSTREAM_EXTRACTION_BLOCKED"
    assert err.status_code == 502

    fmt_err = me_mod._classify_ytdlp_error(
        "ERROR: [youtube] Ddm7VUgw5Vw: Requested format is not available.",
        default_code="EXTRACTION_FAILED",
    )
    assert fmt_err.code == "UPSTREAM_FORMAT_UNAVAILABLE"
    assert fmt_err.status_code == 502

    app_err = me_mod._classify_ytdlp_error(
        "ERROR: [youtube] Ddm7VUgw5Vw: The following content is not available on this app.",
        default_code="EXTRACTION_FAILED",
    )
    assert app_err.code == "UPSTREAM_FORMAT_UNAVAILABLE"
    assert app_err.status_code == 502

    bot_err = me_mod._classify_ytdlp_error(
        "ERROR: [youtube] jNQXAC9IVRw: No video formats found! Confirm you are not a bot",
        default_code="EXTRACTION_FAILED",
    )
    assert bot_err.code == "UPSTREAM_VERIFICATION_REQUIRED"
    assert bot_err.status_code == 422

    unavail_err = me_mod._classify_ytdlp_error(
        "ERROR: [youtube] BaW_jenozKc: This video is unavailable",
        default_code="EXTRACTION_FAILED",
    )
    assert unavail_err.code == "VIDEO_UNAVAILABLE"
    assert unavail_err.status_code == 404

    # When configured cookies return only storyboard formats (0 audio streams),
    # log --list-formats and retry without cookies using robust audio format selector
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t1799999999\tPREF\ttz=UTC\n")
    settings_with_cookies = Settings(project_root=tmp_path, storage_dir=tmp_path / "storage2", ytdlp_js_runtime="auto")
    settings_with_cookies.ensure_directories()
    engine_c = MediaEngine(settings_with_cookies)
    engine_c.prepare_runtime_config()
    cookie_calls: list[list[str]] = []

    async def _fake_cookie_subproc(cmd, **kwargs):
        cookie_calls.append(cmd)
        if "--list-formats" in cmd:
            return 0, "ID EXT\nsb0 mhtml\n", ""
        if "--cookies" in cmd:
            payload = {
                "id": "O1RAUOLTzBc",
                "title": "Test Video",
                "channel": "Test",
                "duration": 120,
                "formats": [{"format_id": "sb0", "ext": "mhtml", "acodec": "none", "vcodec": "none"}],
            }
            return 0, json.dumps(payload), ""
        payload = {
            "id": "O1RAUOLTzBc",
            "title": "Test Video",
            "channel": "Test",
            "duration": 120,
            "formats": [
                {"format_id": "251", "ext": "webm", "acodec": "opus", "vcodec": "none", "abr": 128.0, "asr": 48000}
            ],
        }
        return 0, json.dumps(payload), ""

    monkeypatch.setattr(me_mod, "run_subprocess", _fake_cookie_subproc)
    info2 = asyncio.run(engine_c.extract_info("https://www.youtube.com/watch?v=O1RAUOLTzBc"))
    assert info2.video_id == "O1RAUOLTzBc"
    assert info2.used_cookies is False
    assert info2.best_audio is not None and info2.best_audio["format_id"] == "251"
    extract_cmds = [c for c in cookie_calls if "--dump-single-json" in c]
    list_cmds = [c for c in cookie_calls if "--list-formats" in c]
    assert len(extract_cmds) == 2
    assert len(list_cmds) == 1
    assert me_mod.AUDIO_FORMAT_SELECTOR in extract_cmds[0]
    assert "--extractor-args" not in extract_cmds[1]
    assert "--cookies" in extract_cmds[0]
    assert "--cookies" not in extract_cmds[1]

    # When zero audio formats exist even after retry, UPSTREAM_FORMAT_UNAVAILABLE must be raised (never suppressed)
    async def _fake_all_storyboard(cmd, **kwargs):
        if "--list-formats" in cmd:
            return 0, "sb0 mhtml images", ""
        return 1, "", "ERROR: [youtube] O1RAUOLTzBc: Requested format is not available."

    monkeypatch.setattr(me_mod, "run_subprocess", _fake_all_storyboard)
    with pytest.raises(MediaEngineError) as exc_info:
        asyncio.run(engine_c.extract_info("https://www.youtube.com/watch?v=O1RAUOLTzBc"))
    assert exc_info.value.code == "UPSTREAM_FORMAT_UNAVAILABLE"
    assert exc_info.value.status_code == 502


def test_run_subprocess_handles_large_single_line_output() -> None:
    async def _run() -> None:
        rc, stdout_text, _stderr = await run_subprocess(
            ["python3", "-c", "print('x' * 300000)"],
            timeout_seconds=10,
        )
        assert rc == 0
        assert len(stdout_text.strip()) == 300000

    asyncio.run(_run())


def test_trim_and_loudnorm_mp3_encoding(tmp_path: Path) -> None:
    settings = Settings(project_root=tmp_path, storage_dir=tmp_path / "storage")
    settings.ensure_directories()
    engine = MediaEngine(settings)

    source_wav = tmp_path / "long.wav"
    out_mp3 = tmp_path / "trimmed_norm.mp3"
    _synthesize_wav(source_wav, duration_s=5.0, sample_rate=48000)

    result = asyncio.run(
        engine.convert_to_mp3(
            source_path=source_wav,
            output_path=out_mp3,
            bitrate_kbps=192,
            metadata={"title": "Trimmed", "artist": "Test"},
            trim_start=1.0,
            trim_end=3.5,
            normalize=True,
        )
    )
    assert result.output_audio["trimmed"] is True
    assert result.output_audio["normalized"] is True
    assert 2.2 <= result.output_audio["duration_seconds"] <= 2.8


def test_prepare_runtime_config_decodes_base64_cookies(tmp_path: Path) -> None:
    import base64

    raw_cookies = b"# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tTEST\t1\n"
    b64 = base64.b64encode(raw_cookies).decode("ascii")
    settings = Settings(project_root=tmp_path, storage_dir=tmp_path / "storage", ytdlp_cookies_b64=b64)
    settings.ensure_directories()
    engine = MediaEngine(settings)
    engine.prepare_runtime_config()

    assert settings.runtime_cookies_path.is_file()
    assert settings.runtime_cookies_path.read_bytes() == raw_cookies
    assert "--cookies" in engine._base_ytdlp_args()
