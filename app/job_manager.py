"""Persistent async conversion job queue, SSE progress broadcasting, caching, and Render LRU storage cleanup."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
import shutil
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import Settings
from app.media_engine import MediaEngine, MediaEngineError
from app.storage_db import StorageDB, StoredJobRecord
from app.validators import format_bytes

logger = logging.getLogger(__name__)


def _iso_utc(timestamp: float | None) -> str | None:
    if timestamp is None:
        return None
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat()


@dataclass
class ConversionJob:
    """State record for a single asynchronous audio conversion job."""

    job_id: str
    video_id: str
    canonical_url: str
    quality: int
    batch_id: str | None = None
    trim_start: float | None = None
    trim_end: float | None = None
    normalize: bool = False
    status: str = "pending"
    stage: str = "queued"
    progress: float = 0.0
    title: str | None = None
    channel: str | None = None
    duration_seconds: int | None = None
    thumbnail: str | None = None
    output_path: Path | None = None
    output_filename: str | None = None
    filesize_bytes: int | None = None
    filesize: str | None = None
    source_audio: dict[str, Any] | None = None
    output_audio: dict[str, Any] | None = None
    error_message: str | None = None
    error_code: str | None = None
    error_status_code: int | None = None
    file_expired: bool = False
    download_count: int = 0
    cached: bool = False
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    last_accessed_at: float = field(default_factory=time.time)
    expires_at: float | None = None
    done_event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    task: asyncio.Task[None] | None = field(default=None, repr=False)

    def touch(self) -> None:
        self.updated_at = time.time()

    def to_record(self) -> StoredJobRecord:
        return StoredJobRecord(
            job_id=self.job_id,
            batch_id=self.batch_id,
            video_id=self.video_id,
            canonical_url=self.canonical_url,
            quality=self.quality,
            trim_start=self.trim_start,
            trim_end=self.trim_end,
            normalize=self.normalize,
            status=self.status,
            stage=self.stage,
            progress=self.progress,
            title=self.title,
            channel=self.channel,
            duration_seconds=self.duration_seconds,
            thumbnail=self.thumbnail,
            output_filename=self.output_filename,
            filesize_bytes=self.filesize_bytes,
            filesize=self.filesize,
            source_audio=self.source_audio,
            output_audio=self.output_audio,
            error_message=self.error_message,
            error_code=self.error_code,
            error_status_code=self.error_status_code,
            file_expired=self.file_expired,
            download_count=self.download_count,
            created_at=self.created_at,
            updated_at=self.updated_at,
            last_accessed_at=self.last_accessed_at,
            expires_at=self.expires_at,
        )

    @classmethod
    def from_record(cls, rec: StoredJobRecord, output_dir: Path, cached: bool = False) -> ConversionJob:
        out_path = (output_dir / rec.output_filename) if rec.output_filename else None
        job = cls(
            job_id=rec.job_id,
            batch_id=rec.batch_id,
            video_id=rec.video_id,
            canonical_url=rec.canonical_url,
            quality=rec.quality,
            trim_start=rec.trim_start,
            trim_end=rec.trim_end,
            normalize=rec.normalize,
            status=rec.status,
            stage=rec.stage,
            progress=rec.progress,
            title=rec.title,
            channel=rec.channel,
            duration_seconds=rec.duration_seconds,
            thumbnail=rec.thumbnail,
            output_path=out_path,
            output_filename=rec.output_filename,
            filesize_bytes=rec.filesize_bytes,
            filesize=rec.filesize,
            source_audio=rec.source_audio,
            output_audio=rec.output_audio,
            error_message=rec.error_message,
            error_code=rec.error_code,
            error_status_code=rec.error_status_code,
            file_expired=rec.file_expired,
            download_count=rec.download_count,
            cached=cached,
            created_at=rec.created_at,
            updated_at=rec.updated_at,
            last_accessed_at=rec.last_accessed_at,
            expires_at=rec.expires_at,
        )
        if rec.status in {"completed", "failed"}:
            job.done_event.set()
        return job

    def is_file_available(self) -> bool:
        return bool(
            self.status == "completed"
            and not self.file_expired
            and self.output_path is not None
            and self.output_path.is_file()
        )

    def to_conversion_data(self, public_base_url: str | None = None) -> dict[str, Any]:
        """Return conversion result payload matching the API response schema."""
        download_path = f"/api/download/{self.job_id}"
        stream_path = f"/api/download/{self.job_id}?inline=1"
        payload: dict[str, Any] = {
            "job_id": self.job_id,
            "batch_id": self.batch_id,
            "title": self.title or f"YouTube Video {self.video_id}",
            "video_id": self.video_id,
            "channel": self.channel,
            "duration_seconds": self.duration_seconds,
            "thumbnail": self.thumbnail,
            "format": "mp3",
            "quality": f"{self.quality}kbps",
            "filesize": self.filesize,
            "filesize_bytes": self.filesize_bytes,
            "download_url": download_path,
            "stream_url": stream_path,
            "status_url": f"/api/status/{self.job_id}",
            "stored_on_server": True,
            "cached": self.cached,
            "download_count": self.download_count,
            "created_at": _iso_utc(self.created_at),
            "expires_at": _iso_utc(self.expires_at),
            "source_audio": self.source_audio,
            "output_audio": self.output_audio,
        }
        if public_base_url:
            base = public_base_url.rstrip("/")
            payload["direct_url"] = f"{base}{download_path}"
            payload["direct_stream_url"] = f"{base}{stream_path}"
        return payload

    def to_status_dict(self, public_base_url: str | None = None) -> dict[str, Any]:
        """Return status payload for GET /api/status/{id}."""
        available = self.is_file_available()
        payload: dict[str, Any] = {
            "job_id": self.job_id,
            "batch_id": self.batch_id,
            "video_id": self.video_id,
            "status": self.status,
            "stage": self.stage,
            "progress": round(self.progress, 1),
            "quality": f"{self.quality}kbps",
            "title": self.title,
            "thumbnail": self.thumbnail,
            "cached": self.cached,
            "download_count": self.download_count,
            "created_at": _iso_utc(self.created_at),
            "updated_at": _iso_utc(self.updated_at),
            "expires_at": _iso_utc(self.expires_at),
            "file_available": available,
            "download_url": f"/api/download/{self.job_id}" if available else None,
        }
        if self.status == "completed" and available:
            payload["data"] = self.to_conversion_data(public_base_url=public_base_url)
        elif self.status == "failed":
            payload["error"] = {
                "code": self.error_code or "CONVERSION_FAILED",
                "message": self.error_message or "Unable to process this video",
            }
        return payload

    def to_stored_file_dict(self, public_base_url: str | None = None) -> dict[str, Any]:
        """Return summary metadata for Render server stored-files library."""
        download_path = f"/api/download/{self.job_id}"
        stream_path = f"/api/download/{self.job_id}?inline=1"
        item: dict[str, Any] = {
            "job_id": self.job_id,
            "video_id": self.video_id,
            "title": self.title or f"YouTube Video {self.video_id}",
            "channel": self.channel,
            "thumbnail": self.thumbnail,
            "quality": f"{self.quality}kbps",
            "format": "mp3",
            "filesize": self.filesize,
            "filesize_bytes": self.filesize_bytes,
            "duration_seconds": self.duration_seconds,
            "trimmed": self.trim_start is not None or self.trim_end is not None,
            "normalized": self.normalize,
            "download_count": self.download_count,
            "download_url": download_path,
            "stream_url": stream_path,
            "created_at": _iso_utc(self.created_at),
            "last_accessed_at": _iso_utc(self.last_accessed_at),
            "expires_at": _iso_utc(self.expires_at),
        }
        if public_base_url:
            base = public_base_url.rstrip("/")
            item["direct_url"] = f"{base}{download_path}"
        return item


class JobManager:
    """Manages persistent conversion jobs, caching, SSE events, and Render storage retention."""

    def __init__(self, settings: Settings, engine: MediaEngine, db: StorageDB | None = None) -> None:
        self.settings = settings
        self.engine = engine
        self.db = db or StorageDB(settings.db_path)
        self._active_jobs: dict[str, ConversionJob] = {}
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}
        self._semaphore = asyncio.Semaphore(settings.max_concurrent_jobs)
        self._cleanup_task: asyncio.Task[None] | None = None
        self._shutting_down = False
        self._last_progress_persist: dict[str, float] = {}

    async def start(self) -> None:
        """Initialize storage, recover persisted Render jobs, and launch cleanup loop."""
        self.settings.ensure_directories()
        self.engine.prepare_runtime_config()
        await self.engine.log_startup_diagnostics()
        self._purge_orphan_temp_dirs()
        recovery = self.db.recover_on_startup(self.settings.output_dir)
        if recovery["interrupted_jobs"] or recovery["missing_files"]:
            logger.info(
                "Startup recovery: interrupted=%s missing_files=%s",
                recovery["interrupted_jobs"],
                recovery["missing_files"],
            )
        self._shutting_down = False
        if self._cleanup_task is None or self._cleanup_task.done():
            self._cleanup_task = asyncio.create_task(self._cleanup_loop(), name="job-cleanup-loop")

    async def stop(self) -> None:
        """Gracefully cancel running background tasks and close SQLite connection."""
        self._shutting_down = True
        if self._cleanup_task is not None:
            self._cleanup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._cleanup_task
            self._cleanup_task = None

        active_tasks = [job.task for job in self._active_jobs.values() if job.task is not None and not job.task.done()]
        for task in active_tasks:
            task.cancel()
        if active_tasks:
            await asyncio.gather(*active_tasks, return_exceptions=True)
        self.db.close()

    def stats(self) -> dict[str, Any]:
        """Return combined job counts and Render disk usage statistics."""
        db_stats = self.db.stats()
        return {
            **db_stats,
            "stored_human": format_bytes(db_stats["stored_bytes"]),
            "active_in_memory": len(self._active_jobs),
        }

    def get_job(self, job_id: str) -> ConversionJob | None:
        active = self._active_jobs.get(job_id)
        if active is not None:
            return active
        rec = self.db.get_job(job_id)
        if rec is None:
            return None
        return ConversionJob.from_record(rec, self.settings.output_dir)

    def subscribe(self, job_id: str) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=64)
        self._subscribers.setdefault(job_id, set()).add(q)
        return q

    def unsubscribe(self, job_id: str, q: asyncio.Queue[dict[str, Any]]) -> None:
        subs = self._subscribers.get(job_id)
        if subs:
            subs.discard(q)
            if not subs:
                del self._subscribers[job_id]

    def _emit_event(self, job: ConversionJob, persist: bool = False) -> None:
        if persist:
            self.db.upsert_job(job.to_record())
        subs = self._subscribers.get(job.job_id)
        if not subs:
            return
        snapshot = job.to_status_dict(public_base_url=self.settings.public_base_url)
        for q in list(subs):
            if q.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    q.get_nowait()
            with contextlib.suppress(asyncio.QueueFull):
                q.put_nowait(snapshot)

    def create_or_get_job(
        self,
        video_id: str,
        canonical_url: str,
        quality: int,
        trim_start: float | None = None,
        trim_end: float | None = None,
        normalize: bool = False,
        fresh: bool = False,
        batch_id: str | None = None,
    ) -> tuple[ConversionJob, bool]:
        """Return a cached stored MP3 job if available, otherwise enqueue a new async job."""
        if self.settings.enable_cache and not fresh:
            cached_rec = self.db.find_cached_job(
                video_id=video_id,
                quality=quality,
                trim_start=trim_start,
                trim_end=trim_end,
                normalize=normalize,
                output_dir=self.settings.output_dir,
            )
            if cached_rec is not None:
                return ConversionJob.from_record(cached_rec, self.settings.output_dir, cached=True), True

        in_flight = sum(1 for j in self._active_jobs.values() if j.status in {"pending", "processing"})
        if in_flight >= self.settings.max_queue_size:
            raise MediaEngineError(
                message="Conversion queue is currently full. Please retry shortly.",
                code="QUEUE_FULL",
                status_code=503,
            )

        job_id = self._generate_job_id()
        job = ConversionJob(
            job_id=job_id,
            batch_id=batch_id,
            video_id=video_id,
            canonical_url=canonical_url,
            quality=quality,
            trim_start=trim_start,
            trim_end=trim_end,
            normalize=normalize,
        )
        self._active_jobs[job_id] = job
        self.db.upsert_job(job.to_record())
        job.task = asyncio.create_task(self._run_job(job), name=f"convert-{job_id}")
        return job, False

    def create_job(self, video_id: str, canonical_url: str, quality: int) -> ConversionJob:
        """Backwards-compatible helper returning a newly enqueued conversion job."""
        job, _cached = self.create_or_get_job(
            video_id=video_id,
            canonical_url=canonical_url,
            quality=quality,
            fresh=True,
        )
        return job

    def create_batch(self, items: list[dict[str, Any]]) -> tuple[str, list[tuple[ConversionJob, bool]]]:
        """Create or reuse conversion jobs for a batch request."""
        batch_id = f"b_{secrets.token_urlsafe(8)}"
        results: list[tuple[ConversionJob, bool]] = []
        for item in items:
            job, cached = self.create_or_get_job(
                video_id=item["video_id"],
                canonical_url=item["canonical_url"],
                quality=item["quality"],
                trim_start=item.get("trim_start"),
                trim_end=item.get("trim_end"),
                normalize=item.get("normalize", False),
                fresh=item.get("fresh", False),
                batch_id=batch_id,
            )
            results.append((job, cached))
        return batch_id, results

    def get_batch(self, batch_id: str) -> list[ConversionJob]:
        records = self.db.list_batch_jobs(batch_id)
        jobs: list[ConversionJob] = []
        for rec in records:
            active = self._active_jobs.get(rec.job_id)
            jobs.append(active if active is not None else ConversionJob.from_record(rec, self.settings.output_dir))
        return jobs

    def record_download(self, job: ConversionJob) -> None:
        self.db.increment_download_count(job.job_id)
        job.download_count += 1
        job.last_accessed_at = time.time()

    def delete_stored_file(self, job_id: str) -> bool:
        """Delete a stored MP3 file from Render server storage and remove its record."""
        active = self._active_jobs.get(job_id)
        if active is not None and active.status in {"pending", "processing"}:
            raise MediaEngineError(
                message="Cannot delete an active job while conversion is in progress.",
                code="JOB_IN_PROGRESS",
                status_code=409,
            )
        job = self.get_job(job_id)
        if job is None:
            return False
        if job.output_path is not None:
            with contextlib.suppress(OSError):
                job.output_path.unlink(missing_ok=True)
        self._active_jobs.pop(job_id, None)
        return self.db.delete_job(job_id)

    async def wait_for_completion(self, job: ConversionJob, timeout_seconds: int) -> ConversionJob:
        """Wait for an enqueued job to finish or raise timeout error if deadline expires."""
        try:
            await asyncio.wait_for(job.done_event.wait(), timeout=timeout_seconds)
        except asyncio.TimeoutError as exc:
            raise MediaEngineError(
                message=(
                    f"Conversion exceeded synchronous request timeout ({timeout_seconds}s). "
                    f"Track progress at /api/status/{job.job_id}."
                ),
                code="REQUEST_TIMEOUT",
                status_code=504,
            ) from exc
        return job

    def _generate_job_id(self) -> str:
        while True:
            candidate = secrets.token_urlsafe(9)
            if candidate not in self._active_jobs and self.db.get_job(candidate) is None:
                return candidate

    def _maybe_persist_progress(self, job: ConversionJob) -> None:
        now = time.monotonic()
        last = self._last_progress_persist.get(job.job_id, 0.0)
        persist = (now - last) >= 1.5
        if persist:
            self._last_progress_persist[job.job_id] = now
        self._emit_event(job, persist=persist)

    async def _run_job(self, job: ConversionJob) -> None:
        work_dir = self.settings.temp_dir / job.job_id
        output_filename = f"{job.job_id}.mp3"
        output_path = self.settings.output_dir / output_filename

        try:
            async with self._semaphore:
                if self._shutting_down:
                    raise MediaEngineError(
                        message="Server is shutting down.",
                        code="SERVER_SHUTTING_DOWN",
                        status_code=503,
                    )

                job.status = "processing"
                job.stage = "extracting_info"
                job.progress = 5.0
                job.touch()
                self._emit_event(job, persist=True)

                info_json_path = work_dir / "info.json"
                info = await self.engine.extract_info(job.canonical_url, info_json_path=info_json_path)
                job.title = info.title
                job.channel = info.channel
                job.duration_seconds = info.duration_seconds
                job.thumbnail = info.thumbnail
                job.stage = "downloading_audio"
                job.progress = 15.0
                job.touch()
                self._emit_event(job, persist=True)

                def _on_download_progress(pct: float) -> None:
                    job.progress = max(job.progress, 15.0 + (pct * 0.50))
                    job.touch()
                    self._maybe_persist_progress(job)

                source_path, source_probe = await self.engine.download_audio(
                    job.canonical_url,
                    work_dir=work_dir,
                    on_progress=_on_download_progress,
                    info_json_path=info_json_path,
                    include_cookies=info.used_cookies,
                )

                job.stage = "converting_mp3"
                job.progress = max(job.progress, 65.0)
                job.touch()
                self._emit_event(job, persist=True)

                def _on_convert_progress(pct: float) -> None:
                    mapped = 65.0 + (pct * 0.30)
                    job.progress = max(job.progress, min(95.0, mapped))
                    if pct >= 99.0:
                        job.stage = "verifying_output"
                    job.touch()
                    self._maybe_persist_progress(job)

                result = await self.engine.convert_to_mp3(
                    source_path=source_path,
                    output_path=output_path,
                    bitrate_kbps=job.quality,
                    metadata={
                        "title": info.title,
                        "artist": info.channel,
                        "comment": f"YouTube ID: {job.video_id}",
                    },
                    source_probe=source_probe,
                    on_progress=_on_convert_progress,
                    trim_start=job.trim_start,
                    trim_end=job.trim_end,
                    normalize=job.normalize,
                )

                job.output_path = result.output_path
                job.output_filename = output_filename
                job.filesize_bytes = result.filesize_bytes
                job.filesize = result.filesize
                job.source_audio = result.source_audio
                job.output_audio = result.output_audio
                job.stage = "completed"
                job.status = "completed"
                job.progress = 100.0
                now = time.time()
                job.last_accessed_at = now
                job.expires_at = (
                    (now + self.settings.file_ttl_seconds) if self.settings.file_ttl_seconds > 0 else None
                )
                job.touch()
                self._emit_event(job, persist=True)
                self.cleanup_expired(now=now)
                logger.info(
                    "Job %s stored on server: video=%s quality=%skbps size=%s",
                    job.job_id,
                    job.video_id,
                    job.quality,
                    job.filesize,
                )

        except MediaEngineError as exc:
            job.status = "failed"
            job.stage = "failed"
            job.error_message = exc.message
            job.error_code = exc.code
            job.error_status_code = exc.status_code
            job.touch()
            with contextlib.suppress(OSError):
                output_path.unlink(missing_ok=True)
            self._emit_event(job, persist=True)
            logger.warning("Job %s failed (%s): %s", job.job_id, exc.code, exc.message)

        except asyncio.CancelledError:
            job.status = "failed"
            job.stage = "failed"
            job.error_message = "Conversion job was cancelled."
            job.error_code = "JOB_CANCELLED"
            job.error_status_code = 500
            job.touch()
            with contextlib.suppress(OSError):
                output_path.unlink(missing_ok=True)
            self._emit_event(job, persist=True)
            raise

        except Exception as exc:  # pragma: no cover - defensive safeguard
            logger.exception("Unexpected error in conversion job %s", job.job_id)
            job.status = "failed"
            job.stage = "failed"
            job.error_message = f"Unable to process this video ({type(exc).__name__})."
            job.error_code = "CONVERSION_FAILED"
            job.error_status_code = 500
            job.touch()
            with contextlib.suppress(OSError):
                output_path.unlink(missing_ok=True)
            self._emit_event(job, persist=True)

        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
            self._last_progress_persist.pop(job.job_id, None)
            job.done_event.set()
            self._active_jobs.pop(job.job_id, None)

    def cleanup_expired(self, now: float | None = None) -> dict[str, int]:
        """Enforce optional TTL expiry and LRU disk quota eviction for Render storage."""
        current = time.time() if now is None else now
        deleted_files = 0
        evicted_files = 0
        pruned_jobs = 0

        # 1. Time-based expiry (if FILE_TTL_SECONDS > 0)
        for rec in self.db.get_expired_jobs(current):
            if rec.output_filename:
                with contextlib.suppress(OSError):
                    target = self.settings.output_dir / rec.output_filename
                    if target.is_file():
                        target.unlink()
                        deleted_files += 1
            self.db.mark_file_expired(rec.job_id)

        # 2. LRU disk quota enforcement (MAX_STORAGE_MB)
        max_bytes = self.settings.max_storage_mb * 1024 * 1024
        stored_bytes = self.db.stats()["stored_bytes"]
        if stored_bytes > max_bytes:
            for rec in self.db.get_lru_eviction_candidates():
                if stored_bytes <= max_bytes:
                    break
                file_size = rec.filesize_bytes or 0
                if rec.output_filename:
                    target = self.settings.output_dir / rec.output_filename
                    with contextlib.suppress(OSError):
                        if target.is_file():
                            file_size = target.stat().st_size
                            target.unlink()
                            deleted_files += 1
                            evicted_files += 1
                stored_bytes = max(0, stored_bytes - file_size)
                self.db.mark_file_expired(rec.job_id)

        # 3. Metadata pruning for old failed/expired jobs
        if self.settings.job_ttl_seconds > 0:
            pruned_jobs = self.db.prune_old_metadata(current - self.settings.job_ttl_seconds)

        # 4. Clean untracked orphan MP3 files in output_dir older than 1 hour
        if self.settings.output_dir.is_dir():
            tracked_rows, _cnt, _bytes = self.db.list_stored_files(limit=100_000, offset=0)
            tracked_names = {r.output_filename for r in tracked_rows if r.output_filename}
            for path in self.settings.output_dir.iterdir():
                if not path.is_file() or path.name in tracked_names:
                    continue
                with contextlib.suppress(OSError):
                    if (current - path.stat().st_mtime) >= 3600:
                        path.unlink(missing_ok=True)
                        deleted_files += 1

        return {
            "deleted_files": deleted_files,
            "evicted_files": evicted_files,
            "pruned_jobs": pruned_jobs,
        }

    def _purge_orphan_temp_dirs(self) -> None:
        if not self.settings.temp_dir.is_dir():
            return
        for entry in self.settings.temp_dir.iterdir():
            shutil.rmtree(entry, ignore_errors=True)

    async def _cleanup_loop(self) -> None:
        while not self._shutting_down:
            await asyncio.sleep(self.settings.cleanup_interval_seconds)
            summary = self.cleanup_expired()
            if summary["deleted_files"] or summary["pruned_jobs"]:
                logger.info(
                    "Storage cleanup: deleted=%s evicted=%s pruned_jobs=%s",
                    summary["deleted_files"],
                    summary["evicted_files"],
                    summary["pruned_jobs"],
                )
