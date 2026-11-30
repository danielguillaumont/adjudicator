"""Owner login: sessions, CSRF, session fixation, rate limiting, and the serve guard."""

from __future__ import annotations

import io
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from adjudicator import cli
from adjudicator.auth import (
    CSRF_COOKIE,
    CSRF_HEADER,
    SESSION_COOKIE,
    LoginThrottle,
    hash_secret,
    new_ingest_token,
    parse_ingest_token,
    password_problem,
    session_digest,
    verify_secret,
)
from adjudicator.auth_store import AuthProblem, active_session, set_owner_password, sign_in
from adjudicator.config import get_settings
from adjudicator.models import LedgerEntry, OwnerAccount, OwnerSession, Tenant

PASSWORD = "correct horse battery staple"


# ------------------------------------------------------------------ pure


def test_secrets_are_hashed_with_argon2id_and_verified() -> None:
    stored = hash_secret(PASSWORD)
    assert stored.startswith("$argon2id$") and PASSWORD not in stored
    assert verify_secret(stored, PASSWORD)
    assert not verify_secret(stored, PASSWORD + "!")
    assert not verify_secret("not a hash", PASSWORD)


def test_weak_passwords_are_refused_with_a_reason() -> None:
    assert password_problem("short") == "Use at least 12 characters."
    assert password_problem(" padded password ") is not None
    assert password_problem(PASSWORD) is None


def test_ingest_tokens_parse_only_in_their_exact_shape() -> None:
    fresh = new_ingest_token()
    assert fresh.token.startswith("adj_ingest_") and fresh.secret_hash.startswith("$argon2id$")
    lookup, secret = parse_ingest_token(f"Bearer {fresh.token}") or ("", "")
    assert lookup == fresh.lookup and verify_secret(fresh.secret_hash, secret)
    for bad in (
        None,
        "",
        fresh.token,
        f"Basic {fresh.token}",
        f"Bearer {fresh.token}x",
        "Bearer adj_ingest_zz_abc",
    ):
        assert parse_ingest_token(bad) is None


def test_the_throttle_limits_failures_per_client_and_overall() -> None:
    now = [1000.0]
    throttle = LoginThrottle(per_client=3, overall=5, window=60, clock=lambda: now[0])
    for _ in range(3):
        assert throttle.retry_after("a") == 0
        throttle.failed("a")
    assert throttle.retry_after("a") > 0
    assert throttle.retry_after("b") == 0
    throttle.failed("b")
    throttle.failed("b")
    assert throttle.retry_after("c") > 0  # five failures overall
    now[0] += 61
    assert throttle.retry_after("a") == 0 and throttle.retry_after("c") == 0


def test_a_success_clears_that_clients_failures() -> None:
    throttle = LoginThrottle(per_client=2, overall=50, window=60)
    throttle.failed("a")
    throttle.succeeded("a")
    throttle.failed("a")
    assert throttle.retry_after("a") == 0


# ------------------------------------------------------------------ owner account


def test_setting_the_password_is_ledgered_and_signs_everyone_out(
    engine: Engine, data_dir: Path
) -> None:
    session = Session(engine)
    set_owner_password(session, username="owner", password=PASSWORD, data_dir=data_dir, actor="t")
    first = sign_in(session, username="owner", password=PASSWORD, hours=12)
    assert first is not None
    set_owner_password(
        session, username="owner", password=PASSWORD + " 2", data_dir=data_dir, actor="t"
    )
    assert active_session(session, first.token, idle_minutes=120) is None
    entries = session.scalars(
        select(LedgerEntry).where(LedgerEntry.entry_type == "owner.password_set")
    ).all()
    assert [e.payload["created"] for e in entries] == [True, False]
    assert all(PASSWORD not in str(e.payload) for e in entries)
    stored = session.scalars(select(OwnerAccount)).one()
    assert PASSWORD not in stored.password_hash


def test_a_weak_password_changes_nothing(engine: Engine, data_dir: Path) -> None:
    session = Session(engine)
    with pytest.raises(AuthProblem, match="at least 12"):
        set_owner_password(
            session, username="owner", password="short", data_dir=data_dir, actor="t"
        )
    assert session.scalars(select(OwnerAccount)).first() is None


def test_sessions_expire_when_idle_and_store_only_a_hash(engine: Engine, data_dir: Path) -> None:
    session = Session(engine)
    set_owner_password(session, username="owner", password=PASSWORD, data_dir=data_dir, actor="t")
    start = datetime(2026, 11, 30, 9, tzinfo=UTC)
    result = sign_in(session, username="owner", password=PASSWORD, hours=12, now=start)
    assert result is not None
    row = session.scalars(select(OwnerSession)).one()
    assert row.token_sha256 == session_digest(result.token) and result.token != row.token_sha256
    assert active_session(
        session, result.token, idle_minutes=120, now=start + timedelta(minutes=90)
    )
    later = start + timedelta(minutes=90 + 121)
    assert active_session(session, result.token, idle_minutes=120, now=later) is None


def test_cli_sets_the_password_from_stdin(
    engine: Engine,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))
    assert cli.main(["owner", "set-password", "--username", "dana", "--password-stdin"]) == 0
    assert "Owner password set for 'dana'" in capsys.readouterr().out
    monkeypatch.setattr("sys.stdin", io.StringIO("short\n"))
    assert cli.main(["owner", "set-password", "--password-stdin"]) == 1
    assert "Nothing was changed" in capsys.readouterr().err


def test_serving_off_loopback_needs_login() -> None:
    assert cli.serve_problem("127.0.0.1", require_login=False, published_on_loopback=False) is None
    problem = cli.serve_problem("0.0.0.0", require_login=False, published_on_loopback=False)
    assert problem and "ADJ_REQUIRE_LOGIN=1" in problem
    assert cli.serve_problem("0.0.0.0", require_login=True, published_on_loopback=False) is None
    assert cli.serve_problem("0.0.0.0", require_login=False, published_on_loopback=True) is None


# ------------------------------------------------------------------ over HTTP


@pytest.fixture
def secured(
    engine: Engine, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """The API with ADJ_REQUIRE_LOGIN=1, an owner, and one tenant; over https so
    the browser-like client sends Secure cookies."""
    monkeypatch.setenv("ADJ_REQUIRE_LOGIN", "1")
    get_settings.cache_clear()
    session = Session(engine)
    set_owner_password(session, username="owner", password=PASSWORD, data_dir=data_dir, actor="t")
    session.add(
        Tenant(
            display_name="Harbourline Dental Group (fictional)",
            primary_domain="harbourline.example",
        )
    )
    session.commit()
    from adjudicator.main import create_app

    with TestClient(
        create_app(), base_url="https://127.0.0.1", headers={"X-Adjudicator-Client": "tests"}
    ) as client:
        yield client
    get_settings.cache_clear()


def _login(client: TestClient, password: str = PASSWORD) -> str:
    response = client.post("/api/auth/login", json={"username": "owner", "password": password})
    assert response.status_code == 200, response.text
    csrf: str = response.json()["csrfToken"]
    return csrf


def test_without_a_session_only_public_routes_answer(secured: TestClient) -> None:
    assert secured.get("/api/health").status_code == 200
    state = secured.get("/api/auth/session").json()
    assert state == {
        "loginRequired": True,
        "ownerConfigured": True,
        "signedIn": False,
        "username": None,
        "csrfToken": None,
    }
    for path in (
        "/api/runs",
        "/api/ledger",
        "/api/tenants",
        "/api/alerts",
        "/api/collection/tokens",
    ):
        response = secured.get(path)
        assert response.status_code == 401, path
        assert "Sign in" in response.json()["detail"]


def test_signing_in_sets_strict_httponly_secure_cookies(secured: TestClient) -> None:
    response = secured.post("/api/auth/login", json={"username": "owner", "password": PASSWORD})
    cookies = {c.split("=", 1)[0]: c.lower() for c in response.headers.get_list("set-cookie")}
    assert set(cookies) == {SESSION_COOKIE, CSRF_COOKIE}
    for value in cookies.values():
        assert "secure" in value and "samesite=strict" in value and "path=/" in value
    assert "httponly" in cookies[SESSION_COOKIE]
    assert "httponly" not in cookies[CSRF_COOKIE]  # the page echoes it in a header
    assert secured.get("/api/tenants").status_code == 200
    assert secured.get("/api/auth/session").json()["username"] == "owner"


def test_writes_need_the_csrf_token(secured: TestClient) -> None:
    csrf = _login(secured)
    body = {"name": "Nightly collector"}
    missing = secured.post("/api/collection/tokens", json=body)
    assert missing.status_code == 403 and "security token" in missing.json()["detail"]
    wrong = secured.post("/api/collection/tokens", json=body, headers={CSRF_HEADER: "x" * 43})
    assert wrong.status_code == 403
    right = secured.post("/api/collection/tokens", json=body, headers={CSRF_HEADER: csrf})
    assert right.status_code == 201


def test_a_session_id_planted_before_sign_in_is_never_used(secured: TestClient) -> None:
    planted = "attacker-chosen-session-id-0000000000000000"
    secured.cookies.set(SESSION_COOKIE, planted, domain="127.0.0.1")
    _login(secured)
    issued = secured.cookies.get(SESSION_COOKIE)
    assert issued and issued != planted
    secured.cookies.set(SESSION_COOKIE, planted, domain="127.0.0.1")
    assert secured.get("/api/tenants").status_code == 401


def test_signing_in_again_ends_the_previous_session(secured: TestClient) -> None:
    _login(secured)
    first = secured.cookies.get(SESSION_COOKIE)
    _login(secured)
    second = secured.cookies.get(SESSION_COOKIE)
    assert first and second and first != second
    secured.cookies.set(SESSION_COOKIE, first, domain="127.0.0.1")
    assert secured.get("/api/tenants").status_code == 401


def test_failed_sign_ins_are_rate_limited(secured: TestClient) -> None:
    for _ in range(5):
        bad = secured.post("/api/auth/login", json={"username": "owner", "password": "wrong!"})
        assert (
            bad.status_code == 401 and bad.json()["detail"] == "The username or password is wrong."
        )
    blocked = secured.post("/api/auth/login", json={"username": "owner", "password": PASSWORD})
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) > 0
    assert "Too many failed sign-ins" in blocked.json()["detail"]


def test_a_wrong_username_gets_the_same_answer(secured: TestClient) -> None:
    response = secured.post("/api/auth/login", json={"username": "admin", "password": PASSWORD})
    assert response.status_code == 401
    assert response.json()["detail"] == "The username or password is wrong."


def test_signing_out_ends_the_session(secured: TestClient) -> None:
    csrf = _login(secured)
    cookie = secured.cookies.get(SESSION_COOKIE)
    assert secured.post("/api/auth/logout", headers={CSRF_HEADER: csrf}).status_code == 204
    secured.cookies.set(SESSION_COOKIE, cookie or "", domain="127.0.0.1")
    assert secured.get("/api/tenants").status_code == 401


def test_sign_in_is_off_by_default(client: TestClient) -> None:
    assert client.get("/api/auth/session").json()["loginRequired"] is False
    response = client.post("/api/auth/login", json={"username": "owner", "password": PASSWORD})
    assert response.status_code == 409 and "ADJ_REQUIRE_LOGIN=1" in response.json()["detail"]
    assert client.get("/api/tenants").status_code == 200
