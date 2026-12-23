"""SQLite persistence layer for conversion jobs and stored Render MP3 files."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class StoredJobRecord:
    """Persisted conversion job and stored MP3 metadata."""

    job_id: str
    video_id: str
    canonical_url: str
    quality: int
    status: str
    stage: str
    progress: float
    created_at: float
    updated_at: float
    last_accessed_at: float
    batch_id: str | None = None
    trim_start: float | None = None
    trim_end: float | None = None
    normalize: bool = False
    title: str | None = None
    channel: str | None = None
    duration_seconds: int | None = None
    thumbnail: str | None = None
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
    expires_at: float | None = None


def _row_to_record(row: sqlite3.Row) -> StoredJobRecord:
    source_raw = row["source_audio_json"]
    output_raw = row["output_audio_json"]
    return StoredJobRecord(
        job_id=row["job_id"],
        batch_id=row["batch_id"],
        video_id=row["video_id"],
        canonical_url=row["canonical_url"],
        quality=int(row["quality"]),
        trim_start=row["trim_start"],
        trim_end=row["trim_end"],
        normalize=bool(row["normalize"]),
        status=row["status"],
        stage=row["stage"],
        progress=float(row["progress"]),
        title=row["title"],
        channel=row["channel"],
        duration_seconds=row["duration_seconds"],
        thumbnail=row["thumbnail"],
        output_filename=row["output_filename"],
        filesize_bytes=row["filesize_bytes"],
        filesize=row["filesize"],
        source_audio=json.loads(source_raw) if source_raw else None,
        output_audio=json.loads(output_raw) if output_raw else None,
        error_message=row["error_message"],
        error_code=row["error_code"],
        error_status_code=row["error_status_code"],
        file_expired=bool(row["file_expired"]),
        download_count=int(row["download_count"]),
        created_at=float(row["created_at"]),
        updated_at=float(row["updated_at"]),
        last_accessed_at=float(row["last_accessed_at"]),
        expires_at=row["expires_at"],
    )


class StorageDB:
    """Thread-safe SQLite repository storing job state and Render MP3 library metadata."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                job_id TEXT PRIMARY KEY,
                batch_id TEXT,
                video_id TEXT NOT NULL,
                canonical_url TEXT NOT NULL,
                quality INTEGER NOT NULL,
                trim_start REAL,
                trim_end REAL,
                normalize INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL,
                stage TEXT NOT NULL,
                progress REAL NOT NULL DEFAULT 0.0,
                title TEXT,
                channel TEXT,
                duration_seconds INTEGER,
                thumbnail TEXT,
                output_filename TEXT,
                filesize_bytes INTEGER,
                filesize TEXT,
                source_audio_json TEXT,
                output_audio_json TEXT,
                error_message TEXT,
                error_code TEXT,
                error_status_code INTEGER,
                file_expired INTEGER NOT NULL DEFAULT 0,
                download_count INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                last_accessed_at REAL NOT NULL,
                expires_at REAL
            );
            CREATE INDEX IF NOT EXISTS idx_jobs_cache
                ON jobs (video_id, quality, normalize, status, file_expired);
            CREATE INDEX IF NOT EXISTS idx_jobs_batch
                ON jobs (batch_id);
            CREATE INDEX IF NOT EXISTS idx_jobs_lru
                ON jobs (status, file_expired, last_accessed_at);
            CREATE INDEX IF NOT EXISTS idx_jobs_expires
                ON jobs (status, file_expired, expires_at);
            """
        )
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def upsert_job(self, record: StoredJobRecord) -> None:
        """Insert or update a job record atomically."""
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO jobs (
                    job_id, batch_id, video_id, canonical_url, quality,
                    trim_start, trim_end, normalize, status, stage, progress,
                    title, channel, duration_seconds, thumbnail, output_filename,
                    filesize_bytes, filesize, source_audio_json, output_audio_json,
                    error_message, error_code, error_status_code, file_expired,
                    download_count, created_at, updated_at, last_accessed_at, expires_at
                ) VALUES (
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?, ?
                )
                ON CONFLICT(job_id) DO UPDATE SET
                    batch_id = excluded.batch_id,
                    video_id = excluded.video_id,
                    canonical_url = excluded.canonical_url,
                    quality = excluded.quality,
                    trim_start = excluded.trim_start,
                    trim_end = excluded.trim_end,
                    normalize = excluded.normalize,
                    status = excluded.status,
                    stage = excluded.stage,
                    progress = excluded.progress,
                    title = excluded.title,
                    channel = excluded.channel,
                    duration_seconds = excluded.duration_seconds,
                    thumbnail = excluded.thumbnail,
                    output_filename = excluded.output_filename,
                    filesize_bytes = excluded.filesize_bytes,
                    filesize = excluded.filesize,
                    source_audio_json = excluded.source_audio_json,
                    output_audio_json = excluded.output_audio_json,
                    error_message = excluded.error_message,
                    error_code = excluded.error_code,
                    error_status_code = excluded.error_status_code,
                    file_expired = excluded.file_expired,
                    download_count = excluded.download_count,
                    updated_at = excluded.updated_at,
                    last_accessed_at = excluded.last_accessed_at,
                    expires_at = excluded.expires_at
                """,
                (
                    record.job_id,
                    record.batch_id,
                    record.video_id,
                    record.canonical_url,
                    record.quality,
                    record.trim_start,
                    record.trim_end,
                    1 if record.normalize else 0,
                    record.status,
                    record.stage,
                    record.progress,
                    record.title,
                    record.channel,
                    record.duration_seconds,
                    record.thumbnail,
                    record.output_filename,
                    record.filesize_bytes,
                    record.filesize,
                    json.dumps(record.source_audio) if record.source_audio is not None else None,
                    json.dumps(record.output_audio) if record.output_audio is not None else None,
                    record.error_message,
                    record.error_code,
                    record.error_status_code,
                    1 if record.file_expired else 0,
                    record.download_count,
                    record.created_at,
                    record.updated_at,
                    record.last_accessed_at,
                    record.expires_at,
                ),
            )
            self._conn.commit()

    def get_job(self, job_id: str) -> StoredJobRecord | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            return _row_to_record(row) if row is not None else None

    def find_cached_job(
        self,
        video_id: str,
        quality: int,
        trim_start: float | None,
        trim_end: float | None,
        normalize: bool,
        output_dir: Path,
    ) -> StoredJobRecord | None:
        """Return an existing stored MP3 record matching exact conversion parameters."""
        now = time.time()
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM jobs
                WHERE video_id = ?
                  AND quality = ?
                  AND trim_start IS ?
                  AND trim_end IS ?
                  AND normalize = ?
                  AND status = 'completed'
                  AND file_expired = 0
                ORDER BY created_at DESC
                LIMIT 5
                """,
                (video_id, quality, trim_start, trim_end, 1 if normalize else 0),
            ).fetchall()

            for row in rows:
                rec = _row_to_record(row)
                if rec.expires_at is not None and now >= rec.expires_at:
                    continue
                if rec.output_filename:
                    candidate = output_dir / rec.output_filename
                    if candidate.is_file() and candidate.stat().st_size > 0:
                        self._conn.execute(
                            "UPDATE jobs SET last_accessed_at = ? WHERE job_id = ?",
                            (now, rec.job_id),
                        )
                        self._conn.commit()
                        rec.last_accessed_at = now
                        return rec
                # File disappeared from disk; mark expired so future queries skip it.
                self._conn.execute(
                    "UPDATE jobs SET file_expired = 1, updated_at = ? WHERE job_id = ?",
                    (now, rec.job_id),
                )
                self._conn.commit()
            return None

    def recover_on_startup(self, output_dir: Path) -> dict[str, int]:
        """Reconcile persisted SQLite state against Render disk contents on boot."""
        now = time.time()
        interrupted = 0
        missing_files = 0
        with self._lock:
            cur = self._conn.execute(
                """
                UPDATE jobs
                SET status = 'failed',
                    stage = 'failed',
                    error_code = 'SERVER_RESTARTED',
                    error_message = 'Conversion was interrupted because the server restarted.',
                    error_status_code = 503,
                    updated_at = ?
                WHERE status IN ('pending', 'processing')
                """,
                (now,),
            )
            interrupted = cur.rowcount

            rows = self._conn.execute(
                "SELECT job_id, output_filename FROM jobs WHERE status = 'completed' AND file_expired = 0"
            ).fetchall()
            for row in rows:
                filename = row["output_filename"]
                exists = bool(filename and (output_dir / filename).is_file() and (output_dir / filename).stat().st_size > 0)
                if not exists:
                    self._conn.execute(
                        "UPDATE jobs SET file_expired = 1, updated_at = ? WHERE job_id = ?",
                        (now, row["job_id"]),
                    )
                    missing_files += 1
            self._conn.commit()
        return {"interrupted_jobs": interrupted, "missing_files": missing_files}

    def increment_download_count(self, job_id: str) -> None:
        now = time.time()
        with self._lock:
            self._conn.execute(
                """
                UPDATE jobs
                SET download_count = download_count + 1,
                    last_accessed_at = ?
                WHERE job_id = ?
                """,
                (now, job_id),
            )
            self._conn.commit()

    def mark_file_expired(self, job_id: str) -> None:
        now = time.time()
        with self._lock:
            self._conn.execute(
                """
                UPDATE jobs
                SET file_expired = 1,
                    output_filename = NULL,
                    updated_at = ?
                WHERE job_id = ?
                """,
                (now, job_id),
            )
            self._conn.commit()

    def delete_job(self, job_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM jobs WHERE job_id = ?", (job_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def list_batch_jobs(self, batch_id: str) -> list[StoredJobRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM jobs WHERE batch_id = ? ORDER BY created_at ASC",
                (batch_id,),
            ).fetchall()
            return [_row_to_record(row) for row in rows]

    def list_jobs(
        self,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[StoredJobRecord], int]:
        with self._lock:
            if status:
                total = self._conn.execute(
                    "SELECT COUNT(*) FROM jobs WHERE status = ?",
                    (status,),
                ).fetchone()[0]
                rows = self._conn.execute(
                    "SELECT * FROM jobs WHERE status = ? ORDER BY created_at DESC LIMIT ? OFFSET ?",
                    (status, limit, offset),
                ).fetchall()
            else:
                total = self._conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
                rows = self._conn.execute(
                    "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ? OFFSET ?",
                    (limit, offset),
                ).fetchall()
            return [_row_to_record(row) for row in rows], int(total)

    def list_stored_files(
        self,
        search: str | None = None,
        quality: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[StoredJobRecord], int, int]:
        """List active MP3 files stored on server disk with search and totals."""
        clauses = ["status = 'completed'", "file_expired = 0", "output_filename IS NOT NULL"]
        params: list[Any] = []
        if quality is not None:
            clauses.append("quality = ?")
            params.append(quality)
        if search and search.strip():
            like = f"%{search.strip()}%"
            clauses.append("(title LIKE ? OR channel LIKE ? OR video_id LIKE ?)")
            params.extend([like, like, like])

        where_sql = " AND ".join(clauses)
        with self._lock:
            agg = self._conn.execute(
                f"SELECT COUNT(*), COALESCE(SUM(filesize_bytes), 0) FROM jobs WHERE {where_sql}",
                params,
            ).fetchone()
            total_count = int(agg[0])
            total_bytes = int(agg[1])

            rows = self._conn.execute(
                f"SELECT * FROM jobs WHERE {where_sql} ORDER BY created_at DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
            return [_row_to_record(row) for row in rows], total_count, total_bytes

    def stats(self) -> dict[str, int]:
        counts = {
            "pending": 0,
            "processing": 0,
            "completed": 0,
            "failed": 0,
            "stored_files": 0,
            "stored_bytes": 0,
            "total": 0,
        }
        with self._lock:
            for row in self._conn.execute("SELECT status, COUNT(*) AS cnt FROM jobs GROUP BY status").fetchall():
                st = row["status"]
                if st in counts:
                    counts[st] = int(row["cnt"])
                counts["total"] += int(row["cnt"])
            stored = self._conn.execute(
                """
                SELECT COUNT(*), COALESCE(SUM(filesize_bytes), 0)
                FROM jobs
                WHERE status = 'completed' AND file_expired = 0 AND output_filename IS NOT NULL
                """
            ).fetchone()
            counts["stored_files"] = int(stored[0])
            counts["stored_bytes"] = int(stored[1])
        return counts

    def get_expired_jobs(self, now: float) -> list[StoredJobRecord]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM jobs
                WHERE status = 'completed'
                  AND file_expired = 0
                  AND expires_at IS NOT NULL
                  AND expires_at <= ?
                """,
                (now,),
            ).fetchall()
            return [_row_to_record(row) for row in rows]

    def get_lru_eviction_candidates(self) -> list[StoredJobRecord]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM jobs
                WHERE status = 'completed'
                  AND file_expired = 0
                  AND output_filename IS NOT NULL
                ORDER BY last_accessed_at ASC, created_at ASC
                """
            ).fetchall()
            return [_row_to_record(row) for row in rows]

    def prune_old_metadata(self, cutoff_timestamp: float) -> int:
        with self._lock:
            cur = self._conn.execute(
                """
                DELETE FROM jobs
                WHERE (status = 'failed' OR (status = 'completed' AND file_expired = 1))
                  AND updated_at <= ?
                """,
                (cutoff_timestamp,),
            )
            self._conn.commit()
            return cur.rowcount
