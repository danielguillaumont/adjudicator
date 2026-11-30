"""Request guards for a local, unauthenticated API.

* Writes (POST, PUT, PATCH, DELETE) must carry ``X-Adjudicator-Client``. A
  page on another origin can't add a custom header without a CORS preflight,
  which the API refuses, so this blocks cross-site form posts.
* The ``Host`` header must be one of ``Settings.allowed_hosts`` (blocks DNS
  rebinding); see ``main.create_app``.
"""

from __future__ import annotations

from typing import Final

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

CLIENT_HEADER: Final = "X-Adjudicator-Client"
SAFE_METHODS: Final = frozenset({"GET", "HEAD", "OPTIONS"})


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
