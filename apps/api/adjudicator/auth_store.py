"""Owner account, sessions and ingest tokens (database side of ``auth.py``)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from adjudicator import ledger
from adjudicator.auth import (
    INGEST_SCOPE,
    burn_verification,
    hash_secret,
    needs_rehash,
    new_csrf_token,
    new_ingest_token,
    new_session_token,
    parse_ingest_token,
    password_problem,
    session_digest,
    verify_secret,
)
from adjudicator.models import IngestToken, OwnerAccount, OwnerSession, Tenant

USERNAME_MAX = 100
TOKEN_NAME_MAX = 80


class AuthProblem(ValueError):
    """A specific, user-facing reason an auth action can't be done."""


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(UTC)


# ------------------------------------------------------------------ owner


def owner(session: Session) -> OwnerAccount | None:
    return session.scalar(select(OwnerAccount).limit(1))


def set_owner_password(
    session: Session, *, username: str, password: str, data_dir: Path, actor: str
) -> OwnerAccount:
    """Create the owner, or change its password. Every session is signed out."""
    username = username.strip()
    if not username or len(username) > USERNAME_MAX:
        raise AuthProblem(f"Choose a username of 1 to {USERNAME_MAX} characters.")
    problem = password_problem(password)
    if problem:
        raise AuthProblem(problem)
    account = owner(session)
    now = datetime.now(UTC)
    created = account is None
    if account is None:
        account = OwnerAccount(username=username, password_hash=hash_secret(password))
        session.add(account)
    else:
        account.username = username
        account.password_hash = hash_secret(password)
        account.password_changed_at = now
        session.execute(
            update(OwnerSession)
            .where(OwnerSession.owner_id == account.id, OwnerSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
    session.flush()
    ledger.append(
        session,
        entry_type="owner.password_set",
        payload={"username": username, "created": created},
        actor=actor,
        data_dir=data_dir,
    )
    session.commit()
    return account


@dataclass(frozen=True)
class SignIn:
    token: str  # the cookie value; only its hash is stored
    csrf_token: str
    username: str
    expires_at: datetime


def sign_in(
    session: Session,
    *,
    username: str,
    password: str,
    hours: int,
    replaces: str | None = None,
    now: datetime | None = None,
) -> SignIn | None:
    """A new session for the right credentials, or None.

    A fresh random session ID is always issued (never one the browser sent),
    and the session the browser already had, if any, is revoked.
    """
    now = _now(now)
    account = owner(session)
    if account is None or account.username != username.strip():
        burn_verification(password)
        return None
    if not verify_secret(account.password_hash, password):
        return None
    if needs_rehash(account.password_hash):
        account.password_hash = hash_secret(password)
    if replaces:
        _revoke(session, replaces, now)
    token = new_session_token()
    csrf = new_csrf_token()
    expires = now + timedelta(hours=hours)
    session.add(
        OwnerSession(
            owner_id=account.id,
            token_sha256=session_digest(token),
            csrf_token=csrf,
            created_at=now,
            last_seen_at=now,
            expires_at=expires,
        )
    )
    session.commit()
    return SignIn(token, csrf, account.username, expires)


def _revoke(session: Session, token: str, now: datetime) -> None:
    row = session.scalar(
        select(OwnerSession).where(OwnerSession.token_sha256 == session_digest(token))
    )
    if row is not None and row.revoked_at is None:
        row.revoked_at = now


def sign_out(session: Session, token: str | None, now: datetime | None = None) -> None:
    if token:
        _revoke(session, token, _now(now))
        session.commit()


def active_session(
    session: Session, token: str | None, *, idle_minutes: int, now: datetime | None = None
) -> OwnerSession | None:
    """The live session for a cookie value: not revoked, not expired, not idle too long."""
    if not token:
        return None
    now = _now(now)
    row = session.scalar(
        select(OwnerSession).where(OwnerSession.token_sha256 == session_digest(token))
    )
    if row is None or row.revoked_at is not None or row.expires_at <= now:
        return None
    if row.last_seen_at + timedelta(minutes=idle_minutes) <= now:
        row.revoked_at = now
        session.commit()
        return None
    if now - row.last_seen_at > timedelta(minutes=1):
        row.last_seen_at = now
        session.commit()
    return row


# ------------------------------------------------------------------ ingest tokens


@dataclass(frozen=True)
class CreatedToken:
    row: IngestToken
    token: str  # shown once


def create_ingest_token(
    session: Session, tenant: Tenant, *, name: str, data_dir: Path, actor: str
) -> CreatedToken:
    name = " ".join(name.split())
    if not name or len(name) > TOKEN_NAME_MAX:
        raise AuthProblem(f"Name the token (1 to {TOKEN_NAME_MAX} characters), e.g. the collector.")
    fresh = new_ingest_token()
    row = IngestToken(
        tenant_id=tenant.id,
        name=name,
        lookup=fresh.lookup,
        secret_hash=fresh.secret_hash,
        scope=INGEST_SCOPE,
    )
    session.add(row)
    session.flush()
    ledger.append(
        session,
        entry_type="ingest_token.created",
        payload={"tokenId": str(row.id), "name": name, "scope": INGEST_SCOPE},
        actor=actor,
        data_dir=data_dir,
        tenant_id=tenant.id,
    )
    session.commit()
    return CreatedToken(row, fresh.token)


def list_ingest_tokens(session: Session, tenant: Tenant) -> list[IngestToken]:
    return list(
        session.scalars(
            select(IngestToken)
            .where(IngestToken.tenant_id == tenant.id)
            .order_by(IngestToken.created_at.desc())
        )
    )


def revoke_ingest_token(
    session: Session, tenant: Tenant, token_id: uuid.UUID, *, data_dir: Path, actor: str
) -> IngestToken:
    row = session.get(IngestToken, token_id)
    if row is None or row.tenant_id != tenant.id:
        raise AuthProblem("That ingest token doesn't exist. Refresh the list.")
    if row.revoked_at is None:
        row.revoked_at = datetime.now(UTC)
        ledger.append(
            session,
            entry_type="ingest_token.revoked",
            payload={"tokenId": str(row.id), "name": row.name},
            actor=actor,
            data_dir=data_dir,
            tenant_id=tenant.id,
        )
        session.commit()
    return row


def ingest_token_for(session: Session, authorization: str | None) -> IngestToken | None:
    """The live token for an ``Authorization`` header, or None."""
    parsed = parse_ingest_token(authorization)
    if parsed is None:
        return None
    lookup, secret = parsed
    row = session.scalar(select(IngestToken).where(IngestToken.lookup == lookup))
    if row is None:
        burn_verification(secret)
        return None
    if not verify_secret(row.secret_hash, secret) or row.revoked_at is not None:
        return None
    if row.scope != INGEST_SCOPE:
        return None
    row.last_used_at = datetime.now(UTC)
    return row
