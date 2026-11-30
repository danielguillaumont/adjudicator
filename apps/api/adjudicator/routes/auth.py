"""Owner sign-in (only meaningful when ADJ_REQUIRE_LOGIN=1)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from adjudicator.auth import CSRF_COOKIE, SESSION_COOKIE, LoginThrottle
from adjudicator.auth_store import active_session, owner, sign_in, sign_out
from adjudicator.config import get_settings
from adjudicator.database import get_session
from adjudicator.schemas import AuthSession, LoginRequest

router = APIRouter(prefix="/api/auth", tags=["Sign-in"])
SessionDep = Annotated[Session, Depends(get_session)]
SessionCookie = Annotated[str | None, Cookie(alias=SESSION_COOKIE)]


def _throttle(request: Request) -> LoginThrottle:
    throttle: LoginThrottle = request.app.state.login_throttle
    return throttle


def _set_cookies(response: Response, token: str, csrf: str, max_age: int) -> None:
    secure = get_settings().cookie_secure
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=max_age,
        path="/",
        httponly=True,
        secure=secure,
        samesite="strict",
    )
    # Readable by the page so it can echo it in the X-CSRF-Token header.
    response.set_cookie(
        CSRF_COOKIE,
        csrf,
        max_age=max_age,
        path="/",
        httponly=False,
        secure=secure,
        samesite="strict",
    )


def _clear_cookies(response: Response) -> None:
    secure = get_settings().cookie_secure
    for name in (SESSION_COOKIE, CSRF_COOKIE):
        response.delete_cookie(name, path="/", secure=secure, samesite="strict")


@router.get("/session", response_model=AuthSession)
def current(session: SessionDep, cookie: SessionCookie = None) -> AuthSession:
    settings = get_settings()
    if not settings.require_login:
        return AuthSession(login_required=False, owner_configured=False, signed_in=False)
    row = active_session(session, cookie, idle_minutes=settings.session_idle_minutes)
    return AuthSession(
        login_required=True,
        owner_configured=owner(session) is not None,
        signed_in=row is not None,
        username=row.owner.username if row is not None else None,
        csrf_token=row.csrf_token if row is not None else None,
    )


@router.post("/login", response_model=AuthSession)
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    session: SessionDep,
    cookie: SessionCookie = None,
) -> AuthSession:
    settings = get_settings()
    if not settings.require_login:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Sign-in is off: this Adjudicator listens on 127.0.0.1 only. "
            "Set ADJ_REQUIRE_LOGIN=1 to require it.",
        )
    if owner(session) is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "No owner account yet. On the server, run: adj owner set-password",
        )
    throttle = _throttle(request)
    client = request.client.host if request.client else "unknown"
    wait = throttle.retry_after(client)
    if wait:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Too many failed sign-ins. Try again in {max(1, wait // 60)} minute(s).",
            headers={"Retry-After": str(wait)},
        )
    result = sign_in(
        session,
        username=body.username,
        password=body.password,
        hours=settings.session_hours,
        replaces=cookie,
    )
    if result is None:
        throttle.failed(client)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "The username or password is wrong.")
    throttle.succeeded(client)
    _set_cookies(response, result.token, result.csrf_token, settings.session_hours * 3600)
    return AuthSession(
        login_required=True,
        owner_configured=True,
        signed_in=True,
        username=result.username,
        csrf_token=result.csrf_token,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response, session: SessionDep, cookie: SessionCookie = None) -> Response:
    sign_out(session, cookie)
    response.status_code = status.HTTP_204_NO_CONTENT
    _clear_cookies(response)
    return response
