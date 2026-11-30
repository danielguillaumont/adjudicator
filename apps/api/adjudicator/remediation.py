"""Excommunication (approved revocations): plans, guardrails, scripts and verification.

Pure: no database, no network. ``docs/remediation.md`` describes the behaviour and
ADR 0014 the decisions. The guardrails here apply to both the generated
PowerShell script and direct execution (``remediation_execute``):

- never remove the last enabled Global Administrator (direct or through a group);
- never touch an account on the tenant's break-glass list;
- never act on the operator's own account;
- never delete users, groups or apps: only the assignment, membership or
  permission grant is removed (memberships by reference, ``/$ref``), and every
  request is checked against an allow-list before it is sent;
- stop the batch at the first unexpected error (the executor and the script's
  ``Invoke-Revocation``).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final, Literal

from adjudicator.access_review import GLOBAL_ADMIN_KEY
from adjudicator.identity import GLOBAL_ADMIN_TEMPLATE

Action = Literal[
    "remove_role_assignment",
    "remove_role_eligibility",
    "remove_group_member",
    "remove_group_owner",
    "remove_app_role_assignment",
    "reduce_delegated_grant",
    "remove_delegated_grant",
]
State = Literal["planned", "executed", "verified", "not_observed", "failed", "blocked"]

STATES: Final = ("planned", "executed", "verified", "not_observed", "failed", "blocked")
# Still to be done (or re-checked): a later snapshot or a new plan can move these.
OPEN_STATES: Final = frozenset({"planned", "not_observed", "blocked"})

STATE_LABELS: Final[dict[str, str]] = {
    "planned": "Revoked (pending verification)",
    "executed": "Revoked (pending verification)",
    "verified": "Revoked (verified)",
    "not_observed": "Revocation not observed",
    "failed": "Failed",
    "blocked": "Blocked",
}

ACTION_LABELS: Final[dict[str, str]] = {
    "remove_role_assignment": "Remove the role assignment",
    "remove_role_eligibility": "Remove the eligible role assignment (PIM)",
    "remove_group_member": "Remove from the group",
    "remove_group_owner": "Remove as a group owner",
    "remove_app_role_assignment": "Remove the app permission",
    "reduce_delegated_grant": "Remove the delegated permission from the grant",
    "remove_delegated_grant": "Remove the delegated permission grant",
}

BLOCK_BREAK_GLASS: Final = "Break-glass account: Adjudicator never changes it."
BLOCK_OPERATOR: Final = (
    "This is the account running the remediation: Adjudicator never changes its own access."
)
BLOCK_LAST_GLOBAL_ADMIN: Final = (
    "Removing this would leave no enabled Global Administrator, so it isn't done."
)
BLOCK_NO_LOCATOR: Final = (
    "The latest snapshot doesn't hold the identifiers needed to remove this; "
    "remove it in the Microsoft Entra admin center."
)
BLOCK_UNSAFE: Final = "The change failed a safety check and isn't done."

# Least-privileged permissions per action (Microsoft Learn, Graph v1.0; see
# docs/graph-permissions.md). The same names serve as delegated scopes for the
# script and application permissions for direct execution.
PERMISSIONS: Final[dict[str, tuple[str, ...]]] = {
    "remove_role_assignment": ("RoleManagement.ReadWrite.Directory",),
    "remove_role_eligibility": ("RoleEligibilitySchedule.ReadWrite.Directory",),
    "remove_group_member": ("GroupMember.ReadWrite.All",),
    "remove_group_owner": ("Group.ReadWrite.All",),
    "remove_app_role_assignment": ("AppRoleAssignment.ReadWrite.All",),
    "reduce_delegated_grant": ("DelegatedPermissionGrant.ReadWrite.All",),
    "remove_delegated_grant": ("DelegatedPermissionGrant.ReadWrite.All",),
}

_ID: Final = r"[A-Za-z0-9_-]{1,128}"
# Every request Adjudicator may send to change a tenant. Nothing else passes.
_ALLOWED: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    ("DELETE", re.compile(rf"/roleManagement/directory/roleAssignments/{_ID}")),
    ("POST", re.compile(r"/roleManagement/directory/roleEligibilityScheduleRequests")),
    ("DELETE", re.compile(rf"/groups/{_ID}/members/{_ID}/\$ref")),
    ("DELETE", re.compile(rf"/groups/{_ID}/owners/{_ID}/\$ref")),
    ("DELETE", re.compile(rf"/servicePrincipals/{_ID}/appRoleAssignedTo/{_ID}")),
    ("PATCH", re.compile(rf"/oauth2PermissionGrants/{_ID}")),
    ("DELETE", re.compile(rf"/oauth2PermissionGrants/{_ID}")),
)
_ID_ONLY: Final = re.compile(rf"{_ID}")
_SCOPE_VALUE: Final = re.compile(r"[A-Za-z0-9._-]{1,200}")
_DIRECTORY_SCOPE: Final = re.compile(rf"/|/administrativeUnits/{_ID}|/{_ID}")


class UnsafeRequest(ValueError):
    """A request outside the allow-list. Never sent."""


@dataclass(frozen=True)
class Target:
    """One change in the tenant, with the raw Graph identifiers. Local only."""

    action: Action
    principal_object_id: str
    ids: Mapping[str, str]


@dataclass(frozen=True)
class GraphRequest:
    method: Literal["DELETE", "POST", "PATCH"]
    path: str
    body: dict[str, Any] | None = None


@dataclass(frozen=True)
class RevokeItem:
    """A revoke decision, as remediation needs it. Labels are redacted tokens."""

    item_id: str
    fingerprint: str
    principal_object_id: str
    principal_label: str
    resource_name: str
    resource_key: str
    assignment_type: str
    decided_by: str = ""
    decided_at: datetime | None = None
    justification: str = ""


@dataclass(frozen=True)
class LatestGrant:
    """A grant in the latest snapshot, with its locator (raw IDs)."""

    fingerprint: str
    principal_object_id: str
    principal_kind: str
    principal_enabled: bool | None
    resource_key: str
    assignment_type: str
    locator: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Guard:
    break_glass: frozenset[str] = frozenset()
    operator_object_id: str | None = None


@dataclass(frozen=True)
class PlannedRevocation:
    item: RevokeItem
    # None when the grant is no longer in the latest snapshot: nothing to do.
    target: Target | None
    blocked: str | None = None

    @property
    def gone(self) -> bool:
        return self.target is None and self.blocked is None

    @property
    def runnable(self) -> bool:
        return self.target is not None and self.blocked is None


# ------------------------------------------------------------------ targets


def target_for(grant: LatestGrant, revoked_scopes: Mapping[str, set[str]]) -> Target | None:
    """The change that removes exactly this grant, or None without identifiers."""
    loc = grant.locator
    pid = grant.principal_object_id
    kind = grant.assignment_type
    if kind == "active" and loc.get("roleAssignmentId"):
        return Target("remove_role_assignment", pid, {"roleAssignmentId": loc["roleAssignmentId"]})
    if kind == "eligible" and loc.get("roleDefinitionId"):
        ids = {
            "roleDefinitionId": loc["roleDefinitionId"],
            "directoryScopeId": loc.get("directoryScopeId") or "/",
        }
        return Target("remove_role_eligibility", pid, ids)
    if kind in ("member", "owner") and loc.get("groupId"):
        action: Action = "remove_group_member" if kind == "member" else "remove_group_owner"
        ids = {"groupId": loc["groupId"]}
        if loc.get("roleAssignable") == "true":
            ids["roleAssignable"] = "true"
        return Target(action, pid, ids)
    if kind == "app_permission" and loc.get("resourceId") and loc.get("appRoleAssignmentId"):
        ids = {"resourceId": loc["resourceId"], "appRoleAssignmentId": loc["appRoleAssignmentId"]}
        return Target("remove_app_role_assignment", pid, ids)
    if kind == "delegated_grant" and loc.get("grantId"):
        gone = revoked_scopes.get(loc["grantId"], set())
        remaining = " ".join(s for s in loc.get("scope", "").split() if s not in gone)
        if not remaining:
            return Target("remove_delegated_grant", pid, {"grantId": loc["grantId"]})
        return Target(
            "reduce_delegated_grant", pid, {"grantId": loc["grantId"], "scope": remaining}
        )
    return None


def request_for(target: Target) -> GraphRequest:
    """The one Graph request for a target, checked against the allow-list."""
    ids = target.ids
    pid = target.principal_object_id
    request: GraphRequest
    match target.action:
        case "remove_role_assignment":
            request = GraphRequest(
                "DELETE", f"/roleManagement/directory/roleAssignments/{ids['roleAssignmentId']}"
            )
        case "remove_role_eligibility":
            body = {
                "action": "adminRemove",
                "principalId": pid,
                "roleDefinitionId": ids["roleDefinitionId"],
                "directoryScopeId": ids["directoryScopeId"],
                "justification": "Revoked in an Adjudicator access review.",
            }
            request = GraphRequest(
                "POST", "/roleManagement/directory/roleEligibilityScheduleRequests", body
            )
        case "remove_group_member":
            # /$ref removes the membership; without it Graph may delete the member object.
            request = GraphRequest("DELETE", f"/groups/{ids['groupId']}/members/{pid}/$ref")
        case "remove_group_owner":
            request = GraphRequest("DELETE", f"/groups/{ids['groupId']}/owners/{pid}/$ref")
        case "remove_app_role_assignment":
            request = GraphRequest(
                "DELETE",
                f"/servicePrincipals/{ids['resourceId']}"
                f"/appRoleAssignedTo/{ids['appRoleAssignmentId']}",
            )
        case "reduce_delegated_grant":
            request = GraphRequest(
                "PATCH", f"/oauth2PermissionGrants/{ids['grantId']}", {"scope": ids["scope"]}
            )
        case "remove_delegated_grant":
            request = GraphRequest("DELETE", f"/oauth2PermissionGrants/{ids['grantId']}")
        case _:  # pragma: no cover
            raise UnsafeRequest(f"Unknown remediation action {target.action!r}.")
    check_request(request)
    return request


def check_request(request: GraphRequest) -> None:
    """Refuse anything outside the allow-list: no user, group or app is ever deleted."""
    if not any(
        request.method == method and pattern.fullmatch(request.path) for method, pattern in _ALLOWED
    ):
        raise UnsafeRequest(f"{request.method} {request.path} is not an allowed change.")
    body = request.body
    if request.method == "DELETE":
        if body is not None:
            raise UnsafeRequest("A removal never has a body.")
        return
    if body is None:
        raise UnsafeRequest(f"{request.method} {request.path} needs a body.")
    if request.method == "PATCH":
        scope = body.get("scope")
        if set(body) != {"scope"} or not isinstance(scope, str) or not scope.strip():
            raise UnsafeRequest("A grant update may only set a non-empty scope.")
        if not all(_SCOPE_VALUE.fullmatch(s) for s in scope.split()):
            raise UnsafeRequest("A grant update has an unexpected scope value.")
        return
    expected = {"action", "principalId", "roleDefinitionId", "directoryScopeId", "justification"}
    if set(body) != expected or body.get("action") != "adminRemove":
        raise UnsafeRequest("A PIM request may only remove an eligible assignment.")
    if not (
        _ID_ONLY.fullmatch(str(body["principalId"]))
        and _ID_ONLY.fullmatch(str(body["roleDefinitionId"]))
        and _DIRECTORY_SCOPE.fullmatch(str(body["directoryScopeId"]))
    ):
        raise UnsafeRequest("A PIM request has an unexpected identifier.")


def permissions_for(targets: Iterable[Target]) -> list[str]:
    """Graph permissions the targets need (delegated scopes or application permissions)."""
    needed: set[str] = set()
    for t in targets:
        needed.update(PERMISSIONS[t.action])
        if t.action == "remove_group_member" and t.ids.get("roleAssignable") == "true":
            # Role-assignable groups also need RoleManagement.ReadWrite.Directory.
            needed.add("RoleManagement.ReadWrite.Directory")
    if "RoleManagement.ReadWrite.Directory" in needed:
        # The broader permission already covers PIM eligibility requests.
        needed.discard("RoleEligibilitySchedule.ReadWrite.Directory")
    return sorted(needed)


# --------------------------------------------------------------------- plan


def plan(
    items: Sequence[RevokeItem], latest: Mapping[str, LatestGrant], guard: Guard
) -> list[PlannedRevocation]:
    """One planned revocation per revoke decision, with every guardrail applied."""

    def person_block(item: RevokeItem) -> str | None:
        if item.principal_object_id in guard.break_glass:
            return BLOCK_BREAK_GLASS
        if guard.operator_object_id and (
            item.principal_object_id.lower() == guard.operator_object_id.lower()
        ):
            return BLOCK_OPERATOR
        return None

    blocks = {item.item_id: person_block(item) for item in items}
    # Scopes removed from each delegated grant by the decisions that will run.
    revoked_scopes: dict[str, set[str]] = {}
    for item in items:
        grant = latest.get(item.fingerprint)
        if blocks[item.item_id] or grant is None or grant.assignment_type != "delegated_grant":
            continue
        if grant.locator.get("grantId"):
            revoked_scopes.setdefault(grant.locator["grantId"], set()).add(
                grant.locator.get("value", "")
            )

    out: list[PlannedRevocation] = []
    for item in items:
        grant = latest.get(item.fingerprint)
        if grant is None:
            out.append(PlannedRevocation(item, None))
            continue
        target = target_for(grant, revoked_scopes)
        blocked = blocks[item.item_id]
        if blocked is None and target is None:
            blocked = BLOCK_NO_LOCATOR
        if blocked is None and target is not None:
            try:
                request_for(target)
            except UnsafeRequest:
                blocked = BLOCK_UNSAFE
        out.append(PlannedRevocation(item, target, blocked))
    return keep_a_global_admin(out, latest)


def _global_admin_paths(latest: Mapping[str, LatestGrant]) -> dict[str, set[str]]:
    """For each enabled person holding Global Administrator: the grants that give it.

    A person is a Global Administrator directly (an active assignment) or by
    being a member of a group that holds the role.
    """
    holders = [
        g
        for g in latest.values()
        if g.resource_key == GLOBAL_ADMIN_KEY and g.assignment_type == "active"
    ]
    groups = {g.principal_object_id for g in holders if g.principal_kind == "group"}
    paths: dict[str, set[str]] = {}
    for g in holders:
        if g.principal_kind in ("member", "guest") and g.principal_enabled is not False:
            paths.setdefault(g.principal_object_id, set()).add(g.fingerprint)
    for g in latest.values():
        if (
            g.assignment_type == "member"
            and g.resource_key.removeprefix("group:") in groups
            and g.principal_kind in ("member", "guest")
            and g.principal_enabled is not False
        ):
            paths.setdefault(g.principal_object_id, set()).add(g.fingerprint)
    return paths


def keep_a_global_admin(
    planned: list[PlannedRevocation], latest: Mapping[str, LatestGrant]
) -> list[PlannedRevocation]:
    """Block every Global Administrator removal if together they'd leave none."""
    paths = _global_admin_paths(latest)
    all_paths = set().union(*paths.values()) if paths else set()
    removing = {p.item.fingerprint for p in planned if p.runnable}
    touching = removing & all_paths
    if not touching:
        return planned
    if any(fps - removing for fps in paths.values()):
        return planned
    return [
        PlannedRevocation(p.item, p.target, BLOCK_LAST_GLOBAL_ADMIN)
        if p.runnable and p.item.fingerprint in touching
        else p
        for p in planned
    ]


def global_admin_removals(planned: Iterable[PlannedRevocation]) -> list[str]:
    """Principals whose direct Global Administrator assignment the plan removes."""
    return sorted(
        {
            p.item.principal_object_id
            for p in planned
            if p.runnable
            and p.target is not None
            and p.target.action == "remove_role_assignment"
            and p.item.resource_key == GLOBAL_ADMIN_KEY
        }
    )


def plan_hash(planned: Iterable[PlannedRevocation]) -> str:
    """Pins exactly what a dry run checked, so execution can't run a different plan."""
    rows = []
    for p in planned:
        request = request_for(p.target) if p.runnable and p.target else None
        rows.append(
            {
                "item": p.item.item_id,
                "blocked": p.blocked,
                "request": [request.method, request.path, request.body] if request else None,
            }
        )
    data = json.dumps(rows, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


# ------------------------------------------------------------- verification


def verification(present: bool) -> State:
    """A later snapshot settles a revocation: gone is verified, still there is not observed."""
    return "not_observed" if present else "verified"


# ------------------------------------------------------------------- script


def _ps(value: str) -> str:
    """A PowerShell single-quoted string literal."""
    # PowerShell also treats typographic single quotes as quote characters.
    for quote in ("'", *map(chr, (0x2018, 0x2019, 0x201A, 0x201B))):
        value = value.replace(quote, quote * 2)
    return "'" + value + "'"


def _comment(value: str) -> str:
    """Text that is safe on one comment line."""
    return " ".join(value.split()).replace("#>", "# >").replace("<#", "< #")


def _day(value: datetime | None) -> str:
    if value is None:
        return "an unknown date"
    return f"{value.day} {value.strftime('%b %Y')}"


def _action_lines(target: Target) -> list[str]:
    ids = target.ids
    pid = _ps(target.principal_object_id)
    match target.action:
        case "remove_role_assignment":
            return [
                "Remove-MgRoleManagementDirectoryRoleAssignment -UnifiedRoleAssignmentId "
                f"{_ps(ids['roleAssignmentId'])}"
            ]
        case "remove_role_eligibility":
            return [
                "$body = @{",
                "    action           = 'adminRemove'",
                f"    principalId      = {pid}",
                f"    roleDefinitionId = {_ps(ids['roleDefinitionId'])}",
                f"    directoryScopeId = {_ps(ids['directoryScopeId'])}",
                "    justification    = 'Revoked in an Adjudicator access review.'",
                "}",
                "New-MgRoleManagementDirectoryRoleEligibilityScheduleRequest "
                "-BodyParameter $body | Out-Null",
            ]
        case "remove_group_member":
            return [
                f"Remove-MgGroupMemberDirectoryObjectByRef -GroupId {_ps(ids['groupId'])} "
                f"-DirectoryObjectId {pid}"
            ]
        case "remove_group_owner":
            return [
                f"Remove-MgGroupOwnerDirectoryObjectByRef -GroupId {_ps(ids['groupId'])} "
                f"-DirectoryObjectId {pid}"
            ]
        case "remove_app_role_assignment":
            return [
                "Remove-MgServicePrincipalAppRoleAssignedTo "
                f"-ServicePrincipalId {_ps(ids['resourceId'])} "
                f"-AppRoleAssignmentId {_ps(ids['appRoleAssignmentId'])}"
            ]
        case "reduce_delegated_grant":
            return [
                f"Update-MgOauth2PermissionGrant -OAuth2PermissionGrantId {_ps(ids['grantId'])} "
                f"-BodyParameter @{{ scope = {_ps(ids['scope'])} }}"
            ]
        case "remove_delegated_grant":
            return [
                f"Remove-MgOauth2PermissionGrant -OAuth2PermissionGrantId {_ps(ids['grantId'])}"
            ]
    raise UnsafeRequest(f"Unknown remediation action {target.action!r}.")  # pragma: no cover


_SCRIPT_HEAD: Final = r"""
[CmdletBinding(SupportsShouldProcess = $true)]
param()

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
$Cmdlet = $PSCmdlet
""".strip("\n")

# Runs after $TenantId, $TenantDomain, $Scopes and $AllItems are defined.
_SCRIPT_CHECKS: Final = r"""
$context = Get-MgContext
if ($null -eq $context) {
    throw "Not signed in. Run: Connect-MgGraph -TenantId $TenantId -Scopes $($Scopes -join ',')"
}
if ($context.TenantId -ne $TenantId) {
    throw ("Signed in to tenant $($context.TenantId), " +
        "but this script is for $TenantId ($TenantDomain).")
}
if ("$($context.AuthType)" -ne 'Delegated') {
    throw ('Sign in as yourself (Connect-MgGraph -Scopes ...), ' +
        'so the script can protect your own account.')
}
$OperatorId = (Invoke-MgGraphRequest -Method GET -Uri 'v1.0/me?$select=id').id

$script:Done = @()
$script:Skipped = @()

function Write-Outcome {
    $notDone = @($AllItems | Where-Object {
        ($script:Done -notcontains $_) -and ($script:Skipped -notcontains $_)
    })
    Write-Host "Done: $(if ($script:Done) { $script:Done -join ', ' } else { 'none' })."
    Write-Host "Skipped: $(if ($script:Skipped) { $script:Skipped -join ', ' } else { 'none' })."
    Write-Host "Not done: $(if ($notDone) { $notDone -join ', ' } else { 'none' })."
}

function Invoke-Revocation {
    param([int]$Number, [string]$Principal, [string]$Description, [scriptblock]$Action)
    if ($Principal -eq $OperatorId) {
        Write-Warning "[$Number] Skipped, this is your own account: $Description"
        $script:Skipped += $Number
        return
    }
    if (-not $Cmdlet.ShouldProcess($Description, 'Revoke')) {
        $script:Skipped += $Number
        return
    }
    try {
        & $Action
        Write-Host "[$Number] Done: $Description"
        $script:Done += $Number
    }
    catch {
        if ("$_" -match 'Request_ResourceNotFound|ResourceNotFound|does not exist') {
            Write-Host "[$Number] Already gone: $Description"
            $script:Done += $Number
            return
        }
        Write-Host "[$Number] FAILED: $Description"
        Write-Host "$_"
        Write-Host "Stopped at the first unexpected error."
        Write-Host "Nothing after item $Number was attempted."
        Write-Outcome
        exit 1
    }
}
""".strip("\n")


def render_script(
    planned: Sequence[PlannedRevocation],
    *,
    campaign_name: str,
    tenant_name: str,
    tenant_guid: str,
    tenant_domain: str,
    completed_at: datetime | None,
    generated_at: datetime,
) -> str:
    """The reviewed PowerShell script: one commented block per revoke decision."""
    runnable = [(n, p) for n, p in enumerate(planned, start=1) if p.runnable]
    targets = [p.target for _, p in runnable if p.target]
    scopes = sorted({*permissions_for(targets), "User.Read"})
    lines = [
        "<#",
        ".SYNOPSIS",
        "    Excommunication (approved revocations) for the access review",
        f"    {_comment(campaign_name)!r}.",
        "",
        ".DESCRIPTION",
        f"    Tenant: {_comment(tenant_name)} ({_comment(tenant_domain)}).",
        f"    Generated by Adjudicator on {_day(generated_at)} from the review completed "
        f"{_day(completed_at)}.",
        "",
        "    Each block removes one access grant that a reviewer decided to revoke.",
        "    Nothing is deleted: roles, memberships and permissions are removed, never accounts.",
        "    Run it with -WhatIf first. It never changes your own account or a break-glass",
        "    account, refuses to remove the last Global Administrator, and stops at the first",
        "    unexpected error, saying what was and wasn't done.",
        "",
        "    Sign in first, as yourself (Windows PowerShell 5.1 or PowerShell 7):",
        f"    Connect-MgGraph -TenantId {tenant_guid} -Scopes {','.join(scopes)}",
        "",
        "    Afterwards, take a new identity snapshot (adj collect identity) to verify each",
        "    revocation.",
        "#>",
        _SCRIPT_HEAD,
        "",
        f"$TenantId = {_ps(tenant_guid)}",
        f"$TenantDomain = {_ps(tenant_domain)}",
        f"$Scopes = @({', '.join(_ps(s) for s in scopes)})",
        f"$AllItems = @({', '.join(str(n) for n, _ in runnable)})",
        "",
        _SCRIPT_CHECKS,
    ]

    admins = global_admin_removals(planned)
    if admins:
        lines += [
            "",
            "# Guardrail: never remove the last Global Administrator (checked live, right now).",
            f"$GlobalAdminRoleId = {_ps(GLOBAL_ADMIN_TEMPLATE)}",
            f"$RemovingAdmins = @({', '.join(_ps(a) for a in admins)})",
            "$currentAdmins = @(Get-MgRoleManagementDirectoryRoleAssignment -All "
            "-Filter \"roleDefinitionId eq '$GlobalAdminRoleId'\")",
            "$remainingAdmins = @($currentAdmins | Where-Object {",
            "    $RemovingAdmins -notcontains $_.PrincipalId",
            "})",
            "if ($remainingAdmins.Count -lt 1) {",
            "    throw ('Refusing to run: it would leave no Global Administrator. ' +",
            "        'Nothing was changed.')",
            "}",
        ]
    lines.append("")
    total = len(planned)
    for number, p in enumerate(planned, start=1):
        item = p.item
        lines += [
            f"# {'-' * 60} {number} of {total}",
            f"# Revoke: {_comment(item.principal_label)} | {_comment(item.resource_name)} "
            f"({item.assignment_type})",
            f"# Item {item.item_id}",
        ]
        decided = (
            f"# Decided by {_comment(item.decided_by or 'a reviewer')} on {_day(item.decided_at)}"
        )
        lines.append(decided + (f": {_comment(item.justification)}" if item.justification else "."))
        if p.target is None and p.blocked is None:
            lines += ["# Already gone in the latest identity snapshot: nothing to do.", ""]
            continue
        if p.blocked or p.target is None:
            lines += [f"# NOT INCLUDED. {p.blocked}", ""]
            continue
        lines.append(f"# {ACTION_LABELS[p.target.action]}.")
        description = f"{item.principal_label} | {item.resource_name}"
        lines.append(
            f"Invoke-Revocation -Number {number} -Principal {_ps(p.target.principal_object_id)} "
            f"-Description {_ps(_comment(description))} -Action {{"
        )
        lines += [f"    {line}" for line in _action_lines(p.target)]
        lines += ["}", ""]
    lines += ["Write-Outcome", ""]
    return "\n".join(lines)
