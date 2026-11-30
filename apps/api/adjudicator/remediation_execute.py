"""Direct execution of approved revocations (off by default; CLI only).

Requires ``ADJ_ENABLE_REMEDIATION=1`` and a **separate** app registration with
write permissions (``ADJ_REMEDIATION_CLIENT_ID``), never the read-only one used
for snapshots. The sequence is enforced here:

1. **Dry run.** Re-plan against the latest snapshot and settings, identify the
   operator from the access token, check the token holds every permission the
   plan needs, and count Global Administrators live. Ledgered with the plan's
   hash. Nothing is changed.
2. **Execute.** Only with a dry run of the *same* plan in the last 24 hours and
   the tenant's primary domain typed back. Requests go one at a time, each
   checked against the allow-list in ``remediation``. The batch stops at the
   first unexpected error and reports what was and wasn't done. Each outcome is
   ledgered.

Tested only against mocked Graph. The access token is never logged, stored or
put in an error message.
"""

from __future__ import annotations

import base64
import binascii
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import httpx
from sqlalchemy.orm import Session

from adjudicator import ledger
from adjudicator.graph_client import (
    GRAPH_BASE,
    MAX_RETRIES,
    RETRY_STATUSES,
    GraphClient,
    GraphError,
    _error_details,
    _retry_after,
)
from adjudicator.identity import GLOBAL_ADMIN_TEMPLATE
from adjudicator.models import ReviewCampaign, Tenant
from adjudicator.redaction import redact
from adjudicator.remediation import (
    GraphRequest,
    PlannedRevocation,
    check_request,
    global_admin_removals,
    permissions_for,
    request_for,
)
from adjudicator.remediation_store import (
    DRY_RUN_VALID_FOR,
    Plan,
    RemediationProblem,
    last_dry_run,
    make_plan,
    operator_token,
)

FLAG_OFF: Final = (
    "Direct execution is off. Generate the script instead (adj remediate script), or set "
    "ADJ_ENABLE_REMEDIATION=1 with a separate write-capable app registration "
    "(docs/remediation.md)."
)


class ExecutionRefused(RemediationProblem):
    """A precondition for changing the tenant isn't met. Nothing was changed."""


# --------------------------------------------------------------------- token


def token_claims(access_token: str) -> dict[str, Any]:
    """Read (not verify) the claims of a Graph access token: who it is and what it may do.

    Graph verifies the token; Adjudicator only needs the operator's object ID
    (``oid``) and the granted permissions (``roles`` or ``scp``).
    """
    parts = access_token.split(".")
    if len(parts) != 3:
        raise ExecutionRefused("The access token isn't a JWT, so the operator can't be identified.")
    padded = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        claims = json.loads(base64.urlsafe_b64decode(padded))
    except (binascii.Error, ValueError):
        raise ExecutionRefused("The access token can't be read.") from None
    if not isinstance(claims, dict):
        raise ExecutionRefused("The access token can't be read.")
    return claims


@dataclass(frozen=True)
class Operator:
    object_id: str
    tenant_id: str
    granted: frozenset[str]
    app_only: bool

    @classmethod
    def from_token(cls, access_token: str) -> Operator:
        claims = token_claims(access_token)
        object_id = str(claims.get("oid") or "")
        if not object_id:
            raise ExecutionRefused("The access token has no object ID (oid) for the operator.")
        roles = claims.get("roles")
        app_only = isinstance(roles, list) and not claims.get("scp")
        granted = (
            {str(r) for r in roles}
            if app_only and isinstance(roles, list)
            else set(str(claims.get("scp") or "").split())
        )
        return cls(object_id, str(claims.get("tid") or ""), frozenset(granted), app_only)


# -------------------------------------------------------------------- writer


class GraphWriter:
    """Sends only allow-listed changes to Microsoft Graph, one at a time.

    No redirects, the Graph host only, throttling retried. Returns the HTTP
    status; raises ``GraphError`` for anything else.
    """

    def __init__(
        self,
        token_provider: Callable[[], str],
        *,
        base_url: str = GRAPH_BASE,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._provider = token_provider
        self._base = base_url.rstrip("/")
        self._sleep = sleep
        self._http = httpx.Client(transport=transport, timeout=60.0, follow_redirects=False)
        self.sent: list[GraphRequest] = []

    def __repr__(self) -> str:
        return f"GraphWriter(base={self._base!r})"

    def close(self) -> None:
        self._http.close()

    def send(self, request: GraphRequest) -> int:
        check_request(request)
        attempt = 0
        while True:
            self.sent.append(request)
            response = self._http.request(
                request.method,
                f"{self._base}{request.path}",
                headers={
                    "Authorization": f"Bearer {self._provider()}",
                    "Accept": "application/json",
                },
                json=request.body,
            )
            if response.status_code in RETRY_STATUSES and attempt < MAX_RETRIES:
                attempt += 1
                self._sleep(_retry_after(response, attempt))
                continue
            if response.status_code >= 400:
                code, message = _error_details(response)
                raise GraphError(
                    message or f"Graph returned HTTP {response.status_code}.",
                    status=response.status_code,
                    code=code,
                    path=request.path.split("/")[1],
                )
            return response.status_code


# ------------------------------------------------------------------ checks


@dataclass
class Outcome:
    done: list[str] = field(default_factory=list)
    already_gone: list[str] = field(default_factory=list)
    failed: str | None = None
    error: str | None = None
    not_attempted: list[str] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)


def _live_global_admins(reader: GraphClient) -> list[str]:
    path = (
        "/roleManagement/directory/roleAssignments"
        f"?$filter=roleDefinitionId eq '{GLOBAL_ADMIN_TEMPLATE}'&$select=id,principalId"
    )
    return [str(a.get("principalId") or "") for a in reader.all(path)]


def _preflight(
    planned: list[PlannedRevocation], operator: Operator, reader: GraphClient, tenant: Tenant
) -> list[str]:
    """Problems that stop execution, checked live. Empty when it may go ahead."""
    problems = []
    if tenant.tenant_guid and operator.tenant_id.lower() != tenant.tenant_guid.lower():
        problems.append(
            f"Signed in to another tenant, not {tenant.display_name} ({tenant.primary_domain})."
        )
    needed = permissions_for(p.target for p in planned if p.runnable and p.target)
    missing = [
        permission
        for permission in needed
        if permission not in operator.granted
        and not (
            permission == "RoleEligibilitySchedule.ReadWrite.Directory"
            and "RoleManagement.ReadWrite.Directory" in operator.granted
        )
    ]
    if missing:
        problems.append(
            "The remediation app is missing "
            + ", ".join(missing)
            + ". Grant it as shown in docs/graph-permissions.md."
        )
    removing = set(global_admin_removals(planned))
    if removing:
        current = _live_global_admins(reader)
        if not [p for p in current if p not in removing]:
            problems.append(
                "Microsoft Graph shows no Global Administrator would remain. Nothing was changed."
            )
    return problems


def _describe(p: PlannedRevocation) -> str:
    return f"{p.item.principal_label} | {p.item.resource_name}"


# ------------------------------------------------------------------- dry run


def dry_run(
    session: Session,
    *,
    tenant: Tenant,
    campaign: ReviewCampaign,
    data_dir: Path,
    access_token: str,
    reader: GraphClient,
    enabled: bool,
    actor: str,
    now: datetime | None = None,
) -> tuple[Plan, list[str], list[str]]:
    """Plan and check everything, change nothing. Returns (plan, lines, problems). Commits."""
    if not enabled:
        raise ExecutionRefused(FLAG_OFF)
    operator = Operator.from_token(access_token)
    plan = make_plan(
        session,
        tenant=tenant,
        campaign=campaign,
        data_dir=data_dir,
        actor=actor,
        operator_object_id=operator.object_id,
        now=now,
    )
    problems = _preflight(plan.planned, operator, reader, tenant)
    lines = []
    for number, p in enumerate(plan.planned, start=1):
        if p.runnable and p.target:
            request = request_for(p.target)
            lines.append(f"[{number}] Would {request.method}: {_describe(p)}")
        elif p.gone:
            lines.append(f"[{number}] Already gone: {_describe(p)}")
        else:
            lines.append(f"[{number}] Not included: {_describe(p)}. {p.blocked}")
    ledger.append(
        session,
        entry_type="remediation.dry_run",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "campaignId": str(campaign.id),
            "snapshotId": str(plan.snapshot.id),
            "planSha256": plan.hash,
            "operator": operator_token(operator.object_id, tenant),
            "appOnly": operator.app_only,
            "wouldChange": len(plan.runnable),
            "problems": problems,
        },
    )
    session.commit()
    return plan, lines, problems


# ------------------------------------------------------------------- execute


def execute(
    session: Session,
    *,
    tenant: Tenant,
    campaign: ReviewCampaign,
    data_dir: Path,
    access_token: str,
    reader: GraphClient,
    writer: GraphWriter,
    enabled: bool,
    confirm_domain: str,
    actor: str,
    now: datetime | None = None,
) -> Outcome:
    """Carry out the dry-run plan. Stops at the first unexpected error. Commits."""
    if not enabled:
        raise ExecutionRefused(FLAG_OFF)
    domain = (tenant.primary_domain or "").lower()
    if not domain or confirm_domain.strip().lower() != domain:
        raise ExecutionRefused(
            f"Type the tenant's primary domain to confirm: --confirm-domain {tenant.primary_domain}"
        )
    when = now or datetime.now(UTC)
    operator = Operator.from_token(access_token)
    plan = make_plan(
        session,
        tenant=tenant,
        campaign=campaign,
        data_dir=data_dir,
        actor=actor,
        operator_object_id=operator.object_id,
        now=when,
    )
    session.commit()
    previous = last_dry_run(session, tenant, campaign)
    if previous is None:
        raise ExecutionRefused("Run a dry run first: adj remediate dry-run.")
    created = (
        previous.created_at
        if previous.created_at.tzinfo
        else previous.created_at.replace(tzinfo=UTC)
    )
    if previous.payload.get("planSha256") != plan.hash:
        raise ExecutionRefused(
            "The plan changed since the last dry run (a new snapshot, settings or decision). "
            "Run the dry run again."
        )
    if when - created > DRY_RUN_VALID_FOR:
        raise ExecutionRefused("The last dry run is more than 24 hours old. Run it again.")
    problems = _preflight(plan.planned, operator, reader, tenant)
    if problems:
        raise ExecutionRefused(" ".join(problems))
    if not plan.runnable:
        raise ExecutionRefused("There is nothing left to revoke in this review.")

    outcome = Outcome()
    runnable = plan.runnable
    for index, (row, p) in enumerate(runnable):
        assert p.target is not None  # nosec B101 - runnable implies a target
        request = request_for(p.target)
        label = _describe(p)
        try:
            writer.send(request)
            gone = False
        except GraphError as error:
            if error.status == 404:
                gone = True
            else:
                # Graph's message may name objects: redact before storing or ledgering it.
                message = redact(f"{error} (HTTP {error.status})", tenant.redaction_salt)
                _fail(session, tenant, campaign, data_dir, actor, row, p, message, when)
                outcome.failed = label
                outcome.error = message
                outcome.not_attempted = [_describe(q) for _, q in runnable[index + 1 :]]
                outcome.lines.append(f"FAILED: {label}: {message}")
                break
        except httpx.HTTPError as error:
            message = f"Couldn't reach Microsoft Graph ({type(error).__name__})."
            _fail(session, tenant, campaign, data_dir, actor, row, p, message, when)
            outcome.failed = label
            outcome.error = message
            outcome.not_attempted = [_describe(q) for _, q in runnable[index + 1 :]]
            outcome.lines.append(f"FAILED: {label}: {message}")
            break
        row.state = "executed"
        row.mode = "direct"
        row.executed_at = when
        row.updated_at = when
        row.error = None
        session.flush()
        ledger.append(
            session,
            entry_type="remediation.executed",
            tenant_id=tenant.id,
            actor=actor,
            data_dir=data_dir,
            payload={
                "campaignId": str(campaign.id),
                "remediationId": str(row.id),
                "itemId": str(row.review_item_id),
                "principal": row.item.principal_key,
                "resource": row.item.resource_name,
                "action": row.action,
                "request": request.method,
                "alreadyGone": gone,
                "operator": operator_token(operator.object_id, tenant),
            },
        )
        session.commit()
        (outcome.already_gone if gone else outcome.done).append(label)
        outcome.lines.append(f"{'Already gone' if gone else 'Done'}: {label}")
    return outcome


def _fail(
    session: Session,
    tenant: Tenant,
    campaign: ReviewCampaign,
    data_dir: Path,
    actor: str,
    row: Any,
    p: PlannedRevocation,
    message: str,
    when: datetime,
) -> None:
    row.state = "failed"
    row.mode = "direct"
    row.error = message[:500]
    row.updated_at = when
    session.flush()
    ledger.append(
        session,
        entry_type="remediation.failed",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "campaignId": str(campaign.id),
            "remediationId": str(row.id),
            "itemId": str(row.review_item_id),
            "principal": row.item.principal_key,
            "resource": row.item.resource_name,
            "action": row.action,
            "error": message[:500],
        },
    )
    session.commit()
