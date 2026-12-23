"""Starlette application factory, middleware wiring, and exception handlers."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from starlette.applications import Starlette
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from app.auth import ApiKeyMiddleware
from app.config import Settings, load_settings
from app.job_manager import JobManager
from app.media_engine import MediaEngine
from app.rate_limiter import RateLimitMiddleware
from app.routes import (
    batch_create_endpoint,
    batch_status_endpoint,
    convert_endpoint,
    docs_endpoint,
    download_endpoint,
    error_response,
    events_endpoint,
    file_detail_endpoint,
    files_list_endpoint,
    health_endpoint,
    info_endpoint,
    jobs_list_endpoint,
    status_endpoint,
)


def _configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


async def _not_found_handler(_request: Request, _exc: Exception) -> JSONResponse:
    return error_response(
        message="Requested endpoint was not found.",
        code="NOT_FOUND",
        status_code=404,
    )


async def _method_not_allowed_handler(_request: Request, _exc: Exception) -> JSONResponse:
    return error_response(
        message="HTTP method is not allowed for this endpoint.",
        code="METHOD_NOT_ALLOWED",
        status_code=405,
    )


async def _unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
    logging.getLogger(__name__).exception("Unhandled exception: %s", exc)
    return error_response(
        message="An internal server error occurred.",
        code="INTERNAL_ERROR",
        status_code=500,
    )


def create_app(settings: Settings | None = None) -> Starlette:
    """Create and configure the Starlette ASGI application."""
    cfg = settings or load_settings()
    _configure_logging(cfg.log_level)

    engine = MediaEngine(cfg)
    job_manager = JobManager(cfg, engine)

    @asynccontextmanager
    async def lifespan(app: Starlette):
        app.state.settings = cfg
        app.state.engine = engine
        app.state.job_manager = job_manager
        await job_manager.start()
        try:
            yield
        finally:
            await job_manager.stop()

    routes = [
        Route("/", docs_endpoint, methods=["GET"]),
        Route("/docs", docs_endpoint, methods=["GET"]),
        Route("/api/health", health_endpoint, methods=["GET"]),
        Route("/api/info", info_endpoint, methods=["GET"]),
        Route("/api/convert", convert_endpoint, methods=["GET", "POST"]),
        Route("/api/batch", batch_create_endpoint, methods=["POST"]),
        Route("/api/batch/{id:str}", batch_status_endpoint, methods=["GET"]),
        Route("/api/status/{id:str}", status_endpoint, methods=["GET"]),
        Route("/api/events/{id:str}", events_endpoint, methods=["GET"]),
        Route("/api/download/{id:str}", download_endpoint, methods=["GET"]),
        Route("/api/files", files_list_endpoint, methods=["GET"]),
        Route("/api/files/{id:str}", file_detail_endpoint, methods=["GET", "DELETE"]),
        Route("/api/jobs", jobs_list_endpoint, methods=["GET"]),
    ]

    app = Starlette(
        debug=False,
        routes=routes,
        lifespan=lifespan,
        exception_handlers={
            404: _not_found_handler,
            405: _method_not_allowed_handler,
            500: _unhandled_exception_handler,
        },
    )
    app.state.settings = cfg
    app.state.engine = engine
    app.state.job_manager = job_manager

    # Starlette runs outermost-added middleware first: CORS -> Auth -> RateLimit.
    app.add_middleware(RateLimitMiddleware, settings=cfg)
    app.add_middleware(ApiKeyMiddleware, settings=cfg)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )
    return app


app = create_app()
