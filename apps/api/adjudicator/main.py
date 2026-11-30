"""FastAPI application. Routes live under ``/api``; business logic lives in pure modules."""

from __future__ import annotations

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from adjudicator import __version__
from adjudicator.branding import PRODUCT_NAME, PRODUCT_TAGLINE
from adjudicator.config import get_settings
from adjudicator.database import database_ok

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
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Content-Type"],
    )
    app.include_router(system)
    return app


app = create_app()
