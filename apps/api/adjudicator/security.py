"""Request guards for a local, unauthenticated API.

* Writes (POST, PUT, PATCH, DELETE) must carry ``X-Adjudicator-Client``. A
  page on another origin can't add a custom header without a CORS preflight,
  which the API refuses, so this blocks cross-site form posts.
* The ``Host`` header must be one of ``Settings.allowed_hosts`` (blocks DNS
  rebinding); see ``main.create_app``.
* An ingest token (``Authorization: Bearer adj_ingest_...``) is accepted only by
  ``POST /api/ingest/runs``. Sent anywhere else, the request is refused, so a
  collector's token can never read anything.
* With ``ADJ_REQUIRE_LOGIN=1`` every other API route needs the owner's session
  cookie, and writes also need the ``X-CSRF-Token`` header matching that session.
"""

from __future__ import annotations

from typing import Final

from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from adjudicator.auth import CSRF_HEADER, SESSION_COOKIE, looks_like_ingest_token, same_token

CLIENT_HEADER: Final = "X-Adjudicator-Client"
SAFE_METHODS: Final = frozenset({"GET", "HEAD", "OPTIONS"})
INGEST_PATH: Final = "/api/ingest/runs"
# Reachable without a session when login is required.
PUBLIC_PATHS: Final = frozenset(
    {"/api/health", "/api/version", "/api/auth/session", "/api/auth/login", INGEST_PATH}
)


def actor_for(client: str) -> str:
    """Ledger actor for an HTTP write: there are no accounts, so name the client."""
    name = "".join(c for c in client if c.isalnum() or c in "-_. ")[:40].strip() or "unknown"
    return f"owner via {name}"


class RequireClientHeader(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method not in SAFE_METHODS and not request.headers.get(CLIENT_HEADER):
            return JSONResponse(
                {
                    "detail": f"Write requests need the {CLIENT_HEADER} header. "
                    "Use the web app or the adj CLI."
                },
                status_code=403,
            )
        return await call_next(request)


class IngestTokensOnlyIngest(BaseHTTPMiddleware):
    """An ingest token is good for uploading runs and nothing else."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.url.path != INGEST_PATH and looks_like_ingest_token(
            request.headers.get("authorization")
        ):
            return JSONResponse(
                {
                    "detail": "An ingest token can only upload runs (POST /api/ingest/runs). "
                    "It can't read or change anything else."
                },
                status_code=403,
            )
        return await call_next(request)


class RequireOwnerSession(BaseHTTPMiddleware):
    """Owner login (only installed when ``ADJ_REQUIRE_LOGIN=1``)."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        if not path.startswith("/api/") or path in PUBLIC_PATHS:
            return await call_next(request)
        from adjudicator.auth_store import active_session
        from adjudicator.config import get_settings
        from adjudicator.database import get_session_factory

        cookie = request.cookies.get(SESSION_COOKIE)
        idle = get_settings().session_idle_minutes

        def lookup() -> str | None:
            with get_session_factory()() as session:
                row = active_session(session, cookie, idle_minutes=idle)
                return None if row is None else row.csrf_token

        csrf = await run_in_threadpool(lookup)
        if csrf is None:
            return JSONResponse(
                {"detail": "Sign in to continue. Your session has ended or you aren't signed in."},
                status_code=401,
            )
        if request.method not in SAFE_METHODS and not same_token(
            csrf, request.headers.get(CSRF_HEADER)
        ):
            return JSONResponse(
                {
                    "detail": "This page's security token is missing or out of date. "
                    "Reload the page and try again."
                },
                status_code=403,
            )
        return await call_next(request)
