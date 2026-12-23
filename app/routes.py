"""REST API route handlers, SSE progress streams, Stored Files library, and Range downloads."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response, StreamingResponse

from app.config import Settings
from app.docs_page import render_docs_html
from app.job_manager import ConversionJob, JobManager
from app.media_engine import MediaEngine, MediaEngineError
from app.validators import (
    ValidationError,
    format_bytes,
    parse_bool_param,
    parse_quality,
    parse_timestamp,
    parse_youtube_target,
    sanitize_filename,
    validate_job_id,
    validate_trim_range,
)

_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
_CHUNK_SIZE = 64 * 1024


def error_response(message: str, code: str, status_code: int, extra: dict[str, Any] | None = None) -> JSONResponse:
    """Return consistent JSON error responses matching the API specification."""
    body: dict[str, Any] = {
        "status": "error",
        "message": message,
        "code": code,
    }
    if extra:
        body.update(extra)
    return JSONResponse(status_code=status_code, content=body)


def _resolve_public_base(request: Request, settings: Settings) -> str:
    if settings.public_base_url:
        return settings.public_base_url
    return str(request.base_url).rstrip("/")


def _parse_int_query(raw: str | None, default: int, minimum: int, maximum: int, field_name: str) -> int:
    if raw is None or not raw.strip():
        return default
    try:
        val = int(raw.strip())
    except ValueError as exc:
        raise ValidationError(
            message=f"Parameter '{field_name}' must be an integer.",
            code="INVALID_PARAMETER",
            status_code=400,
        ) from exc
    if val < minimum or val > maximum:
        raise ValidationError(
            message=f"Parameter '{field_name}' must be between {minimum} and {maximum}.",
            code="INVALID_PARAMETER",
            status_code=400,
        )
    return val


async def _iter_file_range(path: Path, start: int, end: int):
    remaining = (end - start) + 1
    with path.open("rb") as fh:
        fh.seek(start)
        while remaining > 0:
            chunk = fh.read(min(_CHUNK_SIZE, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def _build_content_disposition(title: str, inline: bool = False) -> str:
    safe_ascii = sanitize_filename(title)
    utf8_name = quote(f"{title.strip() or safe_ascii}.mp3", safe="")
    mode = "inline" if inline else "attachment"
    return f'{mode}; filename="{safe_ascii}.mp3"; filename*=UTF-8\'\'{utf8_name}'


def _parse_range_header(header_val: str, file_size: int) -> tuple[int, int] | None:
    match = _RANGE_RE.match(header_val.strip())
    if not match or file_size <= 0:
        return None
    raw_start, raw_end = match.groups()
    if not raw_start and not raw_end:
        return None
    if not raw_start:
        suffix_len = int(raw_end)
        if suffix_len <= 0:
            return None
        start = max(0, file_size - suffix_len)
        end = file_size - 1
        return start, end
    start = int(raw_start)
    end = int(raw_end) if raw_end else file_size - 1
    if start >= file_size or end < start:
        return None
    return start, min(end, file_size - 1)


async def _parse_json_body(request: Request) -> dict[str, Any]:
    try:
        raw = await request.body()
        if not raw:
            return {}
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValidationError(
            message="Request body must be valid JSON.",
            code="INVALID_JSON",
            status_code=400,
        ) from exc
    if not isinstance(data, dict):
        raise ValidationError(
            message="JSON request body must be an object.",
            code="INVALID_JSON",
            status_code=400,
        )
    return data


async def docs_endpoint(request: Request) -> HTMLResponse:
    """Serve the interactive HTML API documentation page."""
    settings: Settings = request.app.state.settings
    return HTMLResponse(render_docs_html(base_url=_resolve_public_base(request, settings)))


async def health_endpoint(request: Request) -> JSONResponse:
    """Health check reporting binary availability, queue stats, and Render storage usage."""
    engine: MediaEngine = request.app.state.engine
    jobs: JobManager = request.app.state.job_manager
    settings: Settings = request.app.state.settings

    deps = engine.check_dependencies()
    storage_ok = settings.output_dir.is_dir() and settings.temp_dir.is_dir()
    core_ready = bool(deps["ffmpeg"] and deps["ffprobe"] and deps["yt_dlp"])
    healthy = core_ready and storage_ok
    job_stats = jobs.stats()

    return JSONResponse(
        status_code=200 if healthy else 503,
        content={
            "status": "success" if healthy else "error",
            "message": "Service healthy" if healthy else "Required media dependencies missing",
            "data": {
                "dependencies": deps,
                "versions": engine.tool_versions(),
                "js_runtime": engine.resolve_js_runtime(),
                "cookies_configured": engine.cookies_configured(),
                "storage_ready": storage_ok,
                "storage": {
                    "dir": str(settings.storage_dir),
                    "stored_files_count": job_stats["stored_files"],
                    "used_bytes": job_stats["stored_bytes"],
                    "used_human": job_stats["stored_human"],
                    "max_storage_mb": settings.max_storage_mb,
                    "file_ttl_seconds": settings.file_ttl_seconds,
                    "cache_enabled": settings.enable_cache,
                },
                "auth_required": bool(settings.api_keys),
                "jobs": job_stats,
                "limits": {
                    "allowed_qualities": [320, 256, 192, 128],
                    "max_concurrent_jobs": settings.max_concurrent_jobs,
                    "max_batch_size": settings.max_batch_size,
                    "max_duration_seconds": settings.max_duration_seconds,
                    "max_source_size_mb": settings.max_source_size_mb,
                    "file_ttl_seconds": settings.file_ttl_seconds,
                },
            },
        },
    )


async def info_endpoint(request: Request) -> JSONResponse:
    """GET /api/info?url=... – Extract video metadata and audio format information."""
    engine: MediaEngine = request.app.state.engine
    raw_url = request.query_params.get("url")
    try:
        _video_id, canonical_url = parse_youtube_target(raw_url)
        video_info = await engine.extract_info(canonical_url)
    except ValidationError as exc:
        return error_response(exc.message, exc.code, exc.status_code)
    except MediaEngineError as exc:
        return error_response(exc.message, exc.code, exc.status_code)

    return JSONResponse(
        status_code=200,
        content={
            "status": "success",
            "message": "Video metadata retrieved successfully",
            "data": video_info.to_dict(),
        },
    )


async def convert_endpoint(request: Request) -> JSONResponse:
    """GET or POST /api/convert – Convert YouTube audio to persistent MP3 on server."""
    settings: Settings = request.app.state.settings
    jobs: JobManager = request.app.state.job_manager

    try:
        if request.method == "POST":
            params = await _parse_json_body(request)
        else:
            params = dict(request.query_params)

        video_id, canonical_url = parse_youtube_target(params.get("url"))
        quality = parse_quality(params.get("quality"))
        async_mode = parse_bool_param(params.get("async"), default=False)
        normalize = parse_bool_param(params.get("normalize"), default=False)
        fresh = parse_bool_param(params.get("fresh"), default=False)
        trim_start = parse_timestamp(params.get("start"), field_name="start")
        trim_end = parse_timestamp(params.get("end"), field_name="end")
        validate_trim_range(trim_start, trim_end)

        job, cached = jobs.create_or_get_job(
            video_id=video_id,
            canonical_url=canonical_url,
            quality=quality,
            trim_start=trim_start,
            trim_end=trim_end,
            normalize=normalize,
            fresh=fresh,
        )
    except ValidationError as exc:
        return error_response(exc.message, exc.code, exc.status_code)
    except MediaEngineError as exc:
        return error_response(exc.message, exc.code, exc.status_code)

    public_base = _resolve_public_base(request, settings)

    if async_mode and not cached:
        return JSONResponse(
            status_code=202,
            content={
                "status": "success",
                "message": "Conversion job queued",
                "data": {
                    "job_id": job.job_id,
                    "video_id": job.video_id,
                    "job_status": job.status,
                    "quality": f"{job.quality}kbps",
                    "cached": False,
                    "status_url": f"/api/status/{job.job_id}",
                    "events_url": f"/api/events/{job.job_id}",
                    "download_url": f"/api/download/{job.job_id}",
                    "direct_url": f"{public_base}/api/download/{job.job_id}",
                },
            },
        )

    if not cached:
        try:
            await jobs.wait_for_completion(job, timeout_seconds=settings.sync_wait_timeout_seconds)
        except MediaEngineError as exc:
            return error_response(
                exc.message,
                exc.code,
                exc.status_code,
                extra={
                    "job_id": job.job_id,
                    "status_url": f"/api/status/{job.job_id}",
                    "events_url": f"/api/events/{job.job_id}",
                },
            )

    if job.status == "failed":
        return error_response(
            job.error_message or "Unable to process this video",
            job.error_code or "CONVERSION_FAILED",
            job.error_status_code or 500,
            extra={"job_id": job.job_id},
        )

    return JSONResponse(
        status_code=200,
        content={
            "status": "success",
            "message": "Audio converted successfully (cached)" if cached else "Audio converted successfully",
            "data": job.to_conversion_data(public_base_url=public_base),
        },
    )


async def batch_create_endpoint(request: Request) -> JSONResponse:
    """POST /api/batch – Queue multiple YouTube-to-MP3 conversion jobs."""
    settings: Settings = request.app.state.settings
    jobs: JobManager = request.app.state.job_manager

    try:
        body = await _parse_json_body(request)
        raw_items = body.get("items") or body.get("urls")
        if not isinstance(raw_items, list) or not raw_items:
            raise ValidationError(
                message="Provide a non-empty 'items' (or 'urls') array in the JSON request body.",
                code="INVALID_BATCH",
                status_code=400,
            )
        if len(raw_items) > settings.max_batch_size:
            raise ValidationError(
                message=f"Batch size ({len(raw_items)}) exceeds maximum allowed limit of {settings.max_batch_size}.",
                code="BATCH_LIMIT_EXCEEDED",
                status_code=400,
            )

        default_quality = parse_quality(body.get("quality"))
        default_normalize = parse_bool_param(body.get("normalize"), default=False)
        default_fresh = parse_bool_param(body.get("fresh"), default=False)

        parsed_items: list[dict[str, Any]] = []
        for entry in raw_items:
            if isinstance(entry, str):
                vid, canonical = parse_youtube_target(entry)
                parsed_items.append(
                    {
                        "video_id": vid,
                        "canonical_url": canonical,
                        "quality": default_quality,
                        "normalize": default_normalize,
                        "fresh": default_fresh,
                    }
                )
            elif isinstance(entry, dict):
                vid, canonical = parse_youtube_target(entry.get("url"))
                q = parse_quality(entry.get("quality")) if entry.get("quality") is not None else default_quality
                norm = (
                    parse_bool_param(entry.get("normalize"), default=default_normalize)
                    if "normalize" in entry
                    else default_normalize
                )
                fr = parse_bool_param(entry.get("fresh"), default=default_fresh) if "fresh" in entry else default_fresh
                start_s = parse_timestamp(entry.get("start"), field_name="start")
                end_s = parse_timestamp(entry.get("end"), field_name="end")
                validate_trim_range(start_s, end_s)
                parsed_items.append(
                    {
                        "video_id": vid,
                        "canonical_url": canonical,
                        "quality": q,
                        "trim_start": start_s,
                        "trim_end": end_s,
                        "normalize": norm,
                        "fresh": fr,
                    }
                )
            else:
                raise ValidationError(
                    message="Each batch item must be a URL string or an object with 'url'.",
                    code="INVALID_BATCH_ITEM",
                    status_code=400,
                )

        batch_id, created = jobs.create_batch(parsed_items)
    except ValidationError as exc:
        return error_response(exc.message, exc.code, exc.status_code)
    except MediaEngineError as exc:
        return error_response(exc.message, exc.code, exc.status_code)

    public_base = _resolve_public_base(request, settings)
    items_payload = [
        {
            "job_id": job.job_id,
            "video_id": job.video_id,
            "status": job.status,
            "quality": f"{job.quality}kbps",
            "cached": cached,
            "status_url": f"/api/status/{job.job_id}",
            "events_url": f"/api/events/{job.job_id}",
            "download_url": f"/api/download/{job.job_id}",
            "direct_url": f"{public_base}/api/download/{job.job_id}",
        }
        for job, cached in created
    ]

    return JSONResponse(
        status_code=202,
        content={
            "status": "success",
            "message": f"Batch queued ({len(items_payload)} item(s))",
            "data": {
                "batch_id": batch_id,
                "batch_status_url": f"/api/batch/{batch_id}",
                "total": len(items_payload),
                "items": items_payload,
            },
        },
    )


async def batch_status_endpoint(request: Request) -> JSONResponse:
    """GET /api/batch/{id} – Retrieve status of all jobs in a batch."""
    settings: Settings = request.app.state.settings
    jobs: JobManager = request.app.state.job_manager
    raw_id = request.path_params.get("id", "")
    try:
        batch_id = validate_job_id(raw_id)
    except ValidationError as exc:
        return error_response(exc.message, exc.code, exc.status_code)

    batch_jobs = jobs.get_batch(batch_id)
    if not batch_jobs:
        return error_response(f"Batch '{batch_id}' was not found.", "BATCH_NOT_FOUND", 404)

    public_base = _resolve_public_base(request, settings)
    counts = {"pending": 0, "processing": 0, "completed": 0, "failed": 0}
    for j in batch_jobs:
        if j.status in counts:
            counts[j.status] += 1

    overall = "completed" if counts["pending"] == 0 and counts["processing"] == 0 else "processing"
    return JSONResponse(
        status_code=200,
        content={
            "status": "success",
            "message": f"Batch status is {overall}",
            "data": {
                "batch_id": batch_id,
                "batch_status": overall,
                "counts": counts,
                "items": [j.to_status_dict(public_base_url=public_base) for j in batch_jobs],
            },
        },
    )


async def status_endpoint(request: Request) -> JSONResponse:
    """GET /api/status/{id} – Check conversion status and progress."""
    settings: Settings = request.app.state.settings
    jobs: JobManager = request.app.state.job_manager
    raw_id = request.path_params.get("id", "")
    try:
        job_id = validate_job_id(raw_id)
    except ValidationError as exc:
        return error_response(exc.message, exc.code, exc.status_code)

    job = jobs.get_job(job_id)
    if job is None:
        return error_response(
            f"Conversion job '{job_id}' was not found or has expired.",
            "JOB_NOT_FOUND",
            404,
        )

    public_base = _resolve_public_base(request, settings)
    return JSONResponse(
        status_code=200,
        content={
            "status": "success",
            "message": f"Job status is {job.status}",
            "data": job.to_status_dict(public_base_url=public_base),
        },
    )


async def events_endpoint(request: Request) -> Response:
    """GET /api/events/{id} – Stream real-time Server-Sent Events (SSE) progress updates."""
    settings: Settings = request.app.state.settings
    jobs: JobManager = request.app.state.job_manager
    raw_id = request.path_params.get("id", "")
    try:
        job_id = validate_job_id(raw_id)
    except ValidationError as exc:
        return error_response(exc.message, exc.code, exc.status_code)

    job = jobs.get_job(job_id)
    if job is None:
        return error_response(f"Conversion job '{job_id}' was not found.", "JOB_NOT_FOUND", 404)

    public_base = _resolve_public_base(request, settings)

    async def _stream():
        q = jobs.subscribe(job_id)
        try:
            initial = job.to_status_dict(public_base_url=public_base)
            ev_name = initial["status"] if initial["status"] in {"completed", "failed"} else "progress"
            yield f"event: {ev_name}\ndata: {json.dumps(initial)}\n\n"
            if initial["status"] in {"completed", "failed"}:
                return

            while True:
                if await request.is_disconnected():
                    break
                try:
                    snapshot = await asyncio.wait_for(q.get(), timeout=15.0)
                    ev = snapshot["status"] if snapshot["status"] in {"completed", "failed"} else "progress"
                    yield f"event: {ev}\ndata: {json.dumps(snapshot)}\n\n"
                    if snapshot["status"] in {"completed", "failed"}:
                        break
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            jobs.unsubscribe(job_id, q)

    return StreamingResponse(
        _stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


async def download_endpoint(request: Request) -> Response:
    """GET /api/download/{id}[?inline=1] – Stream or download the stored MP3 file."""
    jobs: JobManager = request.app.state.job_manager
    raw_id = request.path_params.get("id", "")
    try:
        job_id = validate_job_id(raw_id)
        inline = parse_bool_param(request.query_params.get("inline"), default=False)
    except ValidationError as exc:
        return error_response(exc.message, exc.code, exc.status_code)

    job = jobs.get_job(job_id)
    if job is None:
        return error_response(
            f"Download '{job_id}' was not found or has expired.",
            "JOB_NOT_FOUND",
            404,
        )
    if job.status in {"pending", "processing"}:
        return error_response(
            f"Conversion job '{job_id}' is currently {job.status}. Poll /api/status/{job_id} until completed.",
            "JOB_NOT_READY",
            409,
        )
    if job.status == "failed":
        return error_response(
            job.error_message or "Conversion failed; no downloadable file is available.",
            job.error_code or "CONVERSION_FAILED",
            409,
        )
    if job.file_expired or job.output_path is None or not job.output_path.is_file():
        return error_response(
            "Converted MP3 file has expired or was removed from server storage.",
            "FILE_EXPIRED",
            410,
        )

    file_path = job.output_path
    file_size = file_path.stat().st_size
    if file_size <= 0:
        return error_response(
            "Converted MP3 file is empty or unreadable.",
            "VERIFICATION_FAILED",
            500,
        )

    title = job.title or job.video_id
    base_headers = {
        "Content-Disposition": _build_content_disposition(title, inline=inline),
        "Accept-Ranges": "bytes",
        "Cache-Control": "private, max-age=300",
    }

    range_header = request.headers.get("range")
    if range_header:
        parsed_range = _parse_range_header(range_header, file_size)
        if parsed_range is None:
            return Response(
                status_code=416,
                headers={"Content-Range": f"bytes */{file_size}"},
            )
        start, end = parsed_range
        if start == 0:
            jobs.record_download(job)
        content_len = (end - start) + 1
        headers = {
            **base_headers,
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Content-Length": str(content_len),
        }
        return StreamingResponse(
            _iter_file_range(file_path, start, end),
            status_code=206,
            media_type="audio/mpeg",
            headers=headers,
        )

    jobs.record_download(job)
    headers = {
        **base_headers,
        "Content-Length": str(file_size),
    }
    return StreamingResponse(
        _iter_file_range(file_path, 0, file_size - 1),
        status_code=200,
        media_type="audio/mpeg",
        headers=headers,
    )


async def files_list_endpoint(request: Request) -> JSONResponse:
    """GET /api/files – List MP3 files currently stored on the Render server."""
    settings: Settings = request.app.state.settings
    jobs: JobManager = request.app.state.job_manager

    try:
        search = request.query_params.get("q")
        raw_quality = request.query_params.get("quality")
        quality = parse_quality(raw_quality) if raw_quality and raw_quality.strip() else None
        limit = _parse_int_query(request.query_params.get("limit"), 25, 1, 100, "limit")
        offset = _parse_int_query(request.query_params.get("offset"), 0, 0, 100_000, "offset")
    except ValidationError as exc:
        return error_response(exc.message, exc.code, exc.status_code)

    records, total_count, total_bytes = jobs.db.list_stored_files(
        search=search,
        quality=quality,
        limit=limit,
        offset=offset,
    )
    public_base = _resolve_public_base(request, settings)
    items = [
        ConversionJob.from_record(rec, settings.output_dir).to_stored_file_dict(public_base_url=public_base)
        for rec in records
    ]

    return JSONResponse(
        status_code=200,
        content={
            "status": "success",
            "message": f"Found {total_count} stored MP3 file(s) on server",
            "data": {
                "total": total_count,
                "limit": limit,
                "offset": offset,
                "storage_used_bytes": total_bytes,
                "storage_used": format_bytes(total_bytes),
                "max_storage_mb": settings.max_storage_mb,
                "items": items,
            },
        },
    )


async def file_detail_endpoint(request: Request) -> JSONResponse:
    """GET or DELETE /api/files/{id} – Inspect or delete a stored MP3 file from Render server."""
    settings: Settings = request.app.state.settings
    jobs: JobManager = request.app.state.job_manager
    raw_id = request.path_params.get("id", "")
    try:
        job_id = validate_job_id(raw_id)
    except ValidationError as exc:
        return error_response(exc.message, exc.code, exc.status_code)

    if request.method == "DELETE":
        try:
            deleted = jobs.delete_stored_file(job_id)
        except MediaEngineError as exc:
            return error_response(exc.message, exc.code, exc.status_code)
        if not deleted:
            return error_response(f"Stored file '{job_id}' was not found.", "JOB_NOT_FOUND", 404)
        return JSONResponse(
            status_code=200,
            content={
                "status": "success",
                "message": f"Stored MP3 '{job_id}' deleted from server storage",
                "data": {"job_id": job_id, "deleted": True},
            },
        )

    job = jobs.get_job(job_id)
    if job is None or not job.is_file_available():
        return error_response(f"Stored MP3 '{job_id}' was not found.", "JOB_NOT_FOUND", 404)

    public_base = _resolve_public_base(request, settings)
    return JSONResponse(
        status_code=200,
        content={
            "status": "success",
            "message": "Stored MP3 metadata retrieved",
            "data": job.to_stored_file_dict(public_base_url=public_base),
        },
    )


async def jobs_list_endpoint(request: Request) -> JSONResponse:
    """GET /api/jobs – List recent and active conversion jobs from SQLite."""
    settings: Settings = request.app.state.settings
    jobs: JobManager = request.app.state.job_manager

    raw_status = request.query_params.get("status")
    status_filter = raw_status.strip().lower() if raw_status and raw_status.strip() else None
    if status_filter and status_filter not in {"pending", "processing", "completed", "failed"}:
        return error_response(
            "Invalid 'status' filter. Allowed: pending, processing, completed, failed.",
            "INVALID_PARAMETER",
            400,
        )

    try:
        limit = _parse_int_query(request.query_params.get("limit"), 25, 1, 100, "limit")
        offset = _parse_int_query(request.query_params.get("offset"), 0, 0, 100_000, "offset")
    except ValidationError as exc:
        return error_response(exc.message, exc.code, exc.status_code)

    records, total = jobs.db.list_jobs(status=status_filter, limit=limit, offset=offset)
    public_base = _resolve_public_base(request, settings)
    items = []
    for rec in records:
        live = jobs.get_job(rec.job_id)
        if live is not None:
            items.append(live.to_status_dict(public_base_url=public_base))

    return JSONResponse(
        status_code=200,
        content={
            "status": "success",
            "message": f"Retrieved {len(items)} job(s)",
            "data": {
                "total": total,
                "limit": limit,
                "offset": offset,
                "items": items,
            },
        },
    )
