"""Optional constant-time API key authentication middleware."""

from __future__ import annotations

import hmac

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.config import Settings

_PUBLIC_PATHS = frozenset({"/", "/docs", "/api/health"})


def _extract_presented_key(request: Request) -> str | None:
    header_key = request.headers.get("x-api-key", "").strip()
    if header_key:
        return header_key

    auth_header = request.headers.get("authorization", "").strip()
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        if token:
            return token

    query_key = request.query_params.get("api_key", "").strip()
    return query_key or None


def _is_valid_key(presented: str | None, allowed_keys: list[str]) -> bool:
    if not presented:
        return False
    return any(hmac.compare_digest(presented, candidate) for candidate in allowed_keys)


class ApiKeyMiddleware(BaseHTTPMiddleware):
    """Enforce API key authentication only when `API_KEYS` is configured."""

    def __init__(self, app, settings: Settings) -> None:
        super().__init__(app)
        self.settings = settings

    async def dispatch(self, request: Request, call_next) -> Response:
        if not self.settings.api_keys:
            return await call_next(request)
        if request.method == "OPTIONS" or request.url.path in _PUBLIC_PATHS:
            return await call_next(request)
        if not request.url.path.startswith("/api/"):
            return await call_next(request)

        presented = _extract_presented_key(request)
        if not _is_valid_key(presented, self.settings.api_keys):
            return JSONResponse(
                status_code=401,
                content={
                    "status": "error",
                    "message": "Invalid or missing API key. Provide X-API-Key header, Bearer token, or api_key parameter.",
                    "code": "UNAUTHORIZED",
                },
                headers={"WWW-Authenticate": "Bearer"},
            )
        return await call_next(request)
