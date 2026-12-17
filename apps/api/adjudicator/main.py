"""FastAPI application. Routes live under ``/api``; business logic lives in pure modules."""

from __future__ import annotations

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from adjudicator import __version__
from adjudicator.auth import CSRF_HEADER, LoginThrottle
from adjudicator.branding import PRODUCT_NAME, PRODUCT_TAGLINE
from adjudicator.config import get_settings
from adjudicator.database import database_ok
from adjudicator.routes import (
    access,
    alerts,
    auth,
    ca,
    collection,
    dockets,
    documents,
    frameworks,
    identity,
    ledger,
    overview,
    policy,
    portfolio,
    posture,
    requests,
    runs,
    tcm,
    witnesses,
    writs,
)
from adjudicator.security import (
    CLIENT_HEADER,
    IngestTokensOnlyIngest,
    RequireClientHeader,
    RequireOwnerSession,
)

system = APIRouter(prefix="/api", tags=["System"])


@system.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "database": "ok" if database_ok() else "unavailable"}


@system.get("/version")
def version() -> dict[str, str]:
    return {"name": PRODUCT_NAME, "version": __version__}


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=f"{PRODUCT_NAME} API", version=__version__, description=PRODUCT_TAGLINE)
    app.state.login_throttle = LoginThrottle()
    # Starlette runs the last-added middleware first: hosts, CORS, the client
    # header on writes, ingest tokens kept to ingest, then (if on) owner login.
    if settings.require_login:
        app.add_middleware(RequireOwnerSession)
    app.add_middleware(IngestTokensOnlyIngest)
    app.add_middleware(RequireClientHeader)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Content-Type", CLIENT_HEADER, CSRF_HEADER],
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
    app.include_router(system)
    app.include_router(runs.router)
    app.include_router(ledger.router)
    app.include_router(frameworks.router)
    app.include_router(dockets.router)
    app.include_router(overview.router)
    app.include_router(writs.router)
    app.include_router(identity.router)
    app.include_router(access.router)
    app.include_router(auth.router)
    app.include_router(collection.router)
    app.include_router(alerts.router)
    app.include_router(tcm.router)
    app.include_router(portfolio.router)
    app.include_router(witnesses.router)
    app.include_router(requests.router)
    app.include_router(ca.router)
    app.include_router(posture.router)
    app.include_router(policy.router)
    app.include_router(documents.router)
    return app


app = create_app()
