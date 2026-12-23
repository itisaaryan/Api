"""End-to-end API tests covering every endpoint, Range downloads, rate limiting, and TTL cleanup."""

from __future__ import annotations

import asyncio
import subprocess
import time
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.main import create_app
from app.media_engine import AudioStreamInfo, MediaEngineError, ProbeAudioInfo, VideoInfo


def _make_sample_wav(target: Path, freq: int = 440) -> None:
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
            f"sine=frequency={freq}:sample_rate=48000:duration=2",
            "-ac",
            "2",
            str(target),
        ],
        check=True,
    )


def _fake_video_info(video_id: str = "BaW_jenozKc") -> VideoInfo:
    return VideoInfo(
        video_id=video_id,
        title="Sample Synth Track",
        thumbnail=f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
        channel="Sample Channel",
        channel_url="https://www.youtube.com/channel/UC123",
        duration_seconds=2,
        duration="00:02",
        webpage_url=f"https://www.youtube.com/watch?v={video_id}",
        is_live=False,
        audio_streams=[
            AudioStreamInfo(
                format_id="251",
                ext="webm",
                acodec="opus",
                abr_kbps=135.0,
                asr_hz=48000,
                channels=2,
                filesize_bytes=34000,
                filesize="33.2 KB",
                audio_only=True,
            )
        ],
        best_audio={
            "format_id": "251",
            "codec": "opus",
            "ext": "webm",
            "bitrate_kbps": 135.0,
            "sample_rate_hz": 48000,
            "channels": 2,
            "filesize": "33.2 KB",
            "audio_only": True,
        },
    )


def _wire_stub_extractor(app, engine) -> None:
    """Stub network yt-dlp calls while keeping real FFmpeg/FFprobe encoding & verification."""

    async def _fake_extract_info(canonical_url: str, info_json_path: Path | None = None) -> VideoInfo:
        vid = canonical_url.split("v=")[-1]
        if vid == "unavail1234":
            raise MediaEngineError(
                message="This YouTube video is unavailable, private, or restricted.",
                code="VIDEO_UNAVAILABLE",
                status_code=404,
            )
        return _fake_video_info(vid)

    async def _fake_download_audio(
        canonical_url: str,
        work_dir: Path,
        on_progress=None,
        info_json_path: Path | None = None,
        include_cookies: bool = True,
    ):
        work_dir.mkdir(parents=True, exist_ok=True)
        wav_path = work_dir / "source.wav"
        _make_sample_wav(wav_path)
        if on_progress is not None:
            res = on_progress(100.0)
            if asyncio.iscoroutine(res):
                await res
        probe: ProbeAudioInfo = await engine.probe_audio(wav_path)
        return wav_path, probe

    engine.extract_info = _fake_extract_info
    engine.download_audio = _fake_download_audio


def test_docs_and_health_endpoints(tmp_path: Path) -> None:
    async def _run() -> None:
        settings = Settings(project_root=tmp_path, storage_dir=tmp_path / "storage")
        app = create_app(settings)
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                docs_res = await client.get("/")
                assert docs_res.status_code == 200
                assert "YouTube to MP3 Converter REST API" in docs_res.text
                assert "/api/convert" in docs_res.text
                assert "JavaScript" in docs_res.text and "Python" in docs_res.text and "PHP" in docs_res.text

                docs_alias = await client.get("/docs")
                assert docs_alias.status_code == 200

                health_res = await client.get("/api/health")
                assert health_res.status_code == 200
                body = health_res.json()
                assert body["status"] == "success"
                assert body["data"]["dependencies"]["ffmpeg"] is True
                assert body["data"]["dependencies"]["ffprobe"] is True

    asyncio.run(_run())


def test_info_convert_status_download_and_cleanup_flow(tmp_path: Path) -> None:
    async def _run() -> None:
        settings = Settings(
            project_root=tmp_path,
            storage_dir=tmp_path / "storage",
            file_ttl_seconds=60,
            rate_limit_enabled=False,
        )
        app = create_app(settings)
        _wire_stub_extractor(app, app.state.engine)

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                # 1. Validation error checks
                bad_info = await client.get("/api/info")
                assert bad_info.status_code == 400
                assert bad_info.json()["status"] == "error"

                bad_quality = await client.get("/api/convert", params={"url": "BaW_jenozKc", "quality": "999"})
                assert bad_quality.status_code == 400
                assert bad_quality.json()["code"] == "INVALID_QUALITY"

                # 2. /api/info
                info_res = await client.get("/api/info", params={"url": "https://youtu.be/BaW_jenozKc"})
                assert info_res.status_code == 200
                info_data = info_res.json()["data"]
                assert info_data["video_id"] == "BaW_jenozKc"
                assert info_data["title"] == "Sample Synth Track"
                assert info_data["audio_info"]["available_streams_count"] == 1

                # 3. Synchronous /api/convert at 320kbps using real FFmpeg encoding
                conv_res = await client.get(
                    "/api/convert",
                    params={"url": "https://www.youtube.com/watch?v=BaW_jenozKc", "quality": "320"},
                )
                assert conv_res.status_code == 200
                conv_json = conv_res.json()
                assert conv_json["status"] == "success"
                assert conv_json["message"] == "Audio converted successfully"
                data = conv_json["data"]
                assert data["format"] == "mp3"
                assert data["quality"] == "320kbps"
                assert data["video_id"] == "BaW_jenozKc"
                assert data["download_url"].startswith("/api/download/")
                assert data["output_audio"]["bitrate_kbps"] >= 310.0

                job_id = data["job_id"]

                # 4. /api/status/{id}
                st_res = await client.get(f"/api/status/{job_id}")
                assert st_res.status_code == 200
                assert st_res.json()["data"]["status"] == "completed"
                assert st_res.json()["data"]["progress"] == 100.0

                # 5. /api/download/{id} full download + verify real MP3 bytes
                dl_res = await client.get(data["download_url"])
                assert dl_res.status_code == 200
                assert dl_res.headers["content-type"].startswith("audio/mpeg")
                assert dl_res.headers["accept-ranges"] == "bytes"
                assert len(dl_res.content) == data["filesize_bytes"]

                downloaded_file = tmp_path / "downloaded.mp3"
                downloaded_file.write_bytes(dl_res.content)
                probed = await app.state.engine.verify_mp3(downloaded_file, expected_bitrate_kbps=320)
                assert probed.codec == "mp3"

                # 6. Range request check
                range_res = await client.get(data["download_url"], headers={"Range": "bytes=0-255"})
                assert range_res.status_code == 206
                assert len(range_res.content) == 256
                assert range_res.headers["content-range"].startswith("bytes 0-255/")

                # 7. Async mode (?async=true) + polling
                async_res = await client.get(
                    "/api/convert",
                    params={"url": "BaW_jenozKc", "quality": "192", "async": "true"},
                )
                assert async_res.status_code == 202
                async_job_id = async_res.json()["data"]["job_id"]

                for _ in range(50):
                    poll = await client.get(f"/api/status/{async_job_id}")
                    if poll.json()["data"]["status"] == "completed":
                        break
                    await asyncio.sleep(0.05)
                assert poll.json()["data"]["status"] == "completed"
                assert poll.json()["data"]["data"]["quality"] == "192kbps"

                # 8. Failed video returns structured error
                fail_res = await client.get("/api/convert", params={"url": "unavail1234"})
                assert fail_res.status_code == 404
                assert fail_res.json()["status"] == "error"
                assert fail_res.json()["code"] == "VIDEO_UNAVAILABLE"

                # 9. Automatic temporary-file cleanup removes expired MP3 -> 410 Gone
                job_obj = app.state.job_manager.get_job(job_id)
                assert job_obj is not None
                job_obj.expires_at = time.time() - 10
                app.state.job_manager.db.upsert_job(job_obj.to_record())
                cleanup_summary = app.state.job_manager.cleanup_expired()
                assert cleanup_summary["deleted_files"] >= 1

                expired_dl = await client.get(data["download_url"])
                assert expired_dl.status_code == 410
                assert expired_dl.json()["code"] == "FILE_EXPIRED"

    asyncio.run(_run())


def test_persistent_storage_cache_batch_files_sse_and_api_key(tmp_path: Path) -> None:
    async def _run() -> None:
        settings = Settings(
            project_root=tmp_path,
            storage_dir=tmp_path / "storage",
            file_ttl_seconds=0,
            enable_cache=True,
            rate_limit_enabled=False,
            api_keys=["secret-render-key"],
        )
        app1 = create_app(settings)
        _wire_stub_extractor(app1, app1.state.engine)

        headers = {"X-API-Key": "secret-render-key"}
        async with app1.router.lifespan_context(app1):
            transport = httpx.ASGITransport(app=app1)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                # 1. Auth enforcement (/api/health stays public; protected routes require key)
                assert (await client.get("/api/health")).status_code == 200
                unauth = await client.get("/api/files")
                assert unauth.status_code == 401
                assert unauth.json()["code"] == "UNAUTHORIZED"

                # 2. POST /api/convert with trim + normalize
                conv1 = await client.post(
                    "/api/convert",
                    headers=headers,
                    json={
                        "url": "BaW_jenozKc",
                        "quality": 256,
                        "start": "0:00",
                        "end": "0:01.5",
                        "normalize": True,
                    },
                )
                assert conv1.status_code == 200
                c1_data = conv1.json()["data"]
                assert c1_data["cached"] is False
                assert c1_data["stored_on_server"] is True
                assert c1_data["direct_url"].startswith("http://testserver/api/download/")
                job_id = c1_data["job_id"]

                # 3. Cached hit on identical parameters
                conv2 = await client.post(
                    "/api/convert",
                    headers=headers,
                    json={
                        "url": "BaW_jenozKc",
                        "quality": 256,
                        "start": 0,
                        "end": 1.5,
                        "normalize": True,
                    },
                )
                assert conv2.status_code == 200
                assert conv2.json()["data"]["cached"] is True
                assert conv2.json()["data"]["job_id"] == job_id

                # 4. SSE /api/events/{id} stream for completed job
                sse = await client.get(f"/api/events/{job_id}", headers=headers)
                assert sse.status_code == 200
                assert "text/event-stream" in sse.headers["content-type"]
                assert "event: completed" in sse.text

                # 5. Inline streaming download increments download_count
                inline_dl = await client.get(f"/api/download/{job_id}?inline=1", headers=headers)
                assert inline_dl.status_code == 200
                assert inline_dl.headers["content-disposition"].startswith("inline;")

                # 6. POST /api/batch + GET /api/batch/{id}
                batch_res = await client.post(
                    "/api/batch",
                    headers=headers,
                    json={"quality": 128, "items": [{"url": "jNQXAC9IVRw"}, {"url": "BaW_jenozKc"}]},
                )
                assert batch_res.status_code == 202
                batch_id = batch_res.json()["data"]["batch_id"]
                for _ in range(50):
                    b_poll = await client.get(f"/api/batch/{batch_id}", headers=headers)
                    if b_poll.json()["data"]["batch_status"] == "completed":
                        break
                    await asyncio.sleep(0.05)
                assert b_poll.json()["data"]["counts"]["completed"] == 2

                # 7. GET /api/files and /api/jobs
                files_res = await client.get("/api/files", headers=headers)
                assert files_res.status_code == 200
                assert files_res.json()["data"]["total"] == 3
                jobs_res = await client.get("/api/jobs", headers=headers)
                assert jobs_res.status_code == 200
                assert jobs_res.json()["data"]["total"] == 3

        # 8. Simulate Render server restart: new app instance using same storage_dir
        app2 = create_app(settings)
        async with app2.router.lifespan_context(app2):
            transport2 = httpx.ASGITransport(app=app2)
            async with httpx.AsyncClient(transport=transport2, base_url="http://testserver") as client2:
                files_after = await client2.get("/api/files", headers=headers)
                assert files_after.status_code == 200
                assert files_after.json()["data"]["total"] == 3

                persisted_dl = await client2.get(f"/api/download/{job_id}", headers=headers)
                assert persisted_dl.status_code == 200
                assert len(persisted_dl.content) > 0

                # 9. DELETE /api/files/{id} removes file from server storage
                del_res = await client2.delete(f"/api/files/{job_id}", headers=headers)
                assert del_res.status_code == 200
                assert del_res.json()["data"]["deleted"] is True
                assert (await client2.get(f"/api/files/{job_id}", headers=headers)).status_code == 404

    asyncio.run(_run())


def test_lru_eviction_and_startup_recovery(tmp_path: Path) -> None:
    from app.storage_db import StoredJobRecord

    settings = Settings(
        project_root=tmp_path,
        storage_dir=tmp_path / "storage",
        max_storage_mb=1,
        rate_limit_enabled=False,
    )
    settings.ensure_directories()

    async def _run() -> None:
        app = create_app(settings)
        async with app.router.lifespan_context(app):
            db = app.state.job_manager.db
            f_old = settings.output_dir / "old_job1.mp3"
            f_new = settings.output_dir / "new_job2.mp3"
            f_old.write_bytes(b"a" * 700_000)
            f_new.write_bytes(b"b" * 700_000)

            now = time.time()
            db.upsert_job(
                StoredJobRecord(
                    job_id="old_job1",
                    video_id="BaW_jenozKc",
                    canonical_url="https://www.youtube.com/watch?v=BaW_jenozKc",
                    quality=320,
                    status="completed",
                    stage="completed",
                    progress=100.0,
                    output_filename="old_job1.mp3",
                    filesize_bytes=700_000,
                    filesize="683.6 KB",
                    created_at=now - 200,
                    updated_at=now - 200,
                    last_accessed_at=now - 200,
                )
            )
            db.upsert_job(
                StoredJobRecord(
                    job_id="new_job2",
                    video_id="jNQXAC9IVRw",
                    canonical_url="https://www.youtube.com/watch?v=jNQXAC9IVRw",
                    quality=320,
                    status="completed",
                    stage="completed",
                    progress=100.0,
                    output_filename="new_job2.mp3",
                    filesize_bytes=700_000,
                    filesize="683.6 KB",
                    created_at=now - 50,
                    updated_at=now - 50,
                    last_accessed_at=now - 10,
                )
            )
            db.upsert_job(
                StoredJobRecord(
                    job_id="stuck_job",
                    video_id="jNQXAC9IVRw",
                    canonical_url="https://www.youtube.com/watch?v=jNQXAC9IVRw",
                    quality=128,
                    status="processing",
                    stage="downloading_audio",
                    progress=42.0,
                    created_at=now - 30,
                    updated_at=now - 30,
                    last_accessed_at=now - 30,
                )
            )

            evict = app.state.job_manager.cleanup_expired(now=now)
            assert evict["evicted_files"] == 1
            assert not f_old.exists()
            assert f_new.exists()

        # Verify startup recovery marks interrupted 'processing' job as SERVER_RESTARTED
        app2 = create_app(settings)
        async with app2.router.lifespan_context(app2):
            recovered = app2.state.job_manager.get_job("stuck_job")
            assert recovered is not None
            assert recovered.status == "failed"
            assert recovered.error_code == "SERVER_RESTARTED"

    asyncio.run(_run())


def test_rate_limiting_middleware_returns_429(tmp_path: Path) -> None:
    async def _run() -> None:
        settings = Settings(
            project_root=tmp_path,
            storage_dir=tmp_path / "storage",
            rate_limit_enabled=True,
            rate_limit_window_seconds=60,
            rate_limit_info_requests=2,
        )
        app = create_app(settings)
        _wire_stub_extractor(app, app.state.engine)

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                r1 = await client.get("/api/info", params={"url": "BaW_jenozKc"})
                r2 = await client.get("/api/info", params={"url": "BaW_jenozKc"})
                r3 = await client.get("/api/info", params={"url": "BaW_jenozKc"})

                assert r1.status_code == 200
                assert r2.status_code == 200
                assert r3.status_code == 429
                assert r3.json()["code"] == "RATE_LIMIT_EXCEEDED"
                assert "retry-after" in r3.headers

    asyncio.run(_run())
