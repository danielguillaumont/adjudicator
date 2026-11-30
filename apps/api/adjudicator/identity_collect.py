"""Collect an identity snapshot from Microsoft Graph (read-only).

The result is a raw snapshot: Graph's own objects, grouped by section, plus
what couldn't be collected and why. ``identity.normalise`` reads it; the store
keeps it as a hashed artifact. Each section names the permission it needs, so
a refusal says exactly which permission to grant (``docs/graph-permissions.md``).

Two kinds of gap are kept apart:

- **missing**: a permission wasn't granted or a section failed. The snapshot
  is ``partial`` and says what's missing.
- **unknown**: the tenant's licence doesn't provide the data (sign-in activity
  needs Entra ID P1 or P2; PIM eligibility needs P2). The snapshot can still be
  complete; those fields show as unknown with the reason, never as "never".
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from adjudicator.graph_client import GraphClient, GraphError
from adjudicator.identity import RAW_SCHEMA

COLLECTOR_VERSION: Final = "graph-identity/1"

USERS_SELECT: Final = (
    "id,displayName,userPrincipalName,userType,accountEnabled,createdDateTime,mail"
)
USERS_PAGE: Final = 500  # Graph's maximum when signInActivity is selected

PERMISSIONS: Final = {
    "licences": "LicenseAssignment.Read.All",
    "users": "User.Read.All",
    "signInActivity": "AuditLog.Read.All",
    "roles": "RoleManagement.Read.Directory",
    "groups": "GroupMember.Read.All",
    "apps": "Application.Read.All",
    "delegatedGrants": "Directory.Read.All",
}

P1_PLANS: Final = frozenset({"AAD_PREMIUM", "AAD_PREMIUM_P2"})
P2_PLANS: Final = frozenset({"AAD_PREMIUM_P2"})

SIGN_IN_NO_LICENCE: Final = (
    "Sign-in activity needs a Microsoft Entra ID P1 or P2 licence, and the tenant has none."
)
SIGN_IN_NO_PERMISSION: Final = (
    "Sign-in activity needs the AuditLog.Read.All permission, which wasn't granted."
)
PIM_NO_LICENCE: Final = (
    "PIM eligible assignments need Microsoft Entra ID P2, and the tenant has none."
)


class GraphPermissionError(GraphError):
    """A required permission is missing, so no snapshot can be taken."""


@dataclass
class _Run:
    client: GraphClient
    raw: dict[str, Any]

    def missing(self, section: str, permission: str, error: GraphError) -> None:
        reason = (
            f"Graph refused access (HTTP {error.status}). Grant {permission} and run it again."
            if error.status in (401, 403)
            else f"Graph failed (HTTP {error.status}): {error}"
        )
        entry = {"section": section, "permission": permission, "reason": reason}
        if entry not in self.raw["missing"]:
            self.raw["missing"].append(entry)

    def section(self, name: str, value: Any) -> None:
        self.raw["sections"][name] = value


def fixed_clock(moment: datetime) -> Callable[[], datetime]:
    """A clock that always says ``moment`` (replaying recordings)."""
    return lambda: moment


def _plans(skus: list[dict[str, Any]]) -> set[str]:
    plans: set[str] = set()
    for sku in skus:
        if str(sku.get("capabilityStatus") or "Enabled") not in ("Enabled", "Warning"):
            continue
        for plan in sku.get("servicePlans") or []:
            if isinstance(plan, dict) and plan.get("provisioningStatus", "Success") == "Success":
                plans.add(str(plan.get("servicePlanName") or ""))
    return plans


def collect(
    client: GraphClient,
    *,
    tenant_guid: str,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict[str, Any]:
    """Collect one snapshot. Raises GraphPermissionError if users can't be read."""
    taken_at = clock().astimezone(UTC)
    raw: dict[str, Any] = {
        "schema": RAW_SCHEMA,
        "collector": COLLECTOR_VERSION,
        "tenantId": tenant_guid,
        "takenAt": taken_at.isoformat().replace("+00:00", "Z"),
        "licence": {},
        "sections": {},
        "missing": [],
        "unknowns": {},
    }
    run = _Run(client, raw)

    # Licences decide whether sign-in activity and PIM are worth asking for.
    has_p1: bool | None
    has_p2: bool | None
    try:
        skus = client.all("/subscribedSkus?$select=skuPartNumber,servicePlans,capabilityStatus")
    except GraphError as error:
        run.missing("licences", PERMISSIONS["licences"], error)
        has_p1 = has_p2 = None
    else:
        plans = _plans(skus)
        has_p1, has_p2 = bool(plans & P1_PLANS), bool(plans & P2_PLANS)
        run.section("licences", [{"skuPartNumber": s.get("skuPartNumber")} for s in skus])
    raw["licence"] = {"entraP1": has_p1, "entraP2": has_p2}

    _users(run, has_p1)
    roles_ok = _roles(run, has_p2)
    if not roles_ok:
        raw["unknowns"].setdefault(
            "pim", "Role data wasn't collected, so PIM eligibility is unknown too."
        )
    _groups(run)
    _apps(run)
    try:
        run.section("oauth2PermissionGrants", client.all("/oauth2PermissionGrants"))
    except GraphError as error:
        run.missing("delegatedGrants", PERMISSIONS["delegatedGrants"], error)
    raw["requests"] = client.requests
    return raw


def _users(run: _Run, has_p1: bool | None) -> None:
    base = f"/users?$select={USERS_SELECT}&$top={USERS_PAGE}"
    if has_p1 is False:
        run.raw["unknowns"]["signInActivity"] = SIGN_IN_NO_LICENCE
    else:
        try:
            run.section(
                "users",
                run.client.all(base.replace(USERS_SELECT, f"{USERS_SELECT},signInActivity")),
            )
            return
        except GraphError as error:
            if error.status not in (400, 401, 403):
                raise
            if error.is_licence_problem:
                run.raw["unknowns"]["signInActivity"] = SIGN_IN_NO_LICENCE
            else:
                run.missing("signInActivity", PERMISSIONS["signInActivity"], error)
                run.raw["unknowns"]["signInActivity"] = SIGN_IN_NO_PERMISSION
    try:
        run.section("users", run.client.all(base))
    except GraphError as error:
        if error.status in (401, 403):
            raise GraphPermissionError(
                "Microsoft Graph refused to list users. The app registration needs the "
                f"{PERMISSIONS['users']} application permission (or the signed-in account "
                "needs it as a delegated permission), with admin consent. "
                "See docs/graph-permissions.md.",
                status=error.status,
                code=error.code,
                path=error.path,
            ) from None
        raise


def _roles(run: _Run, has_p2: bool | None) -> bool:
    permission = PERMISSIONS["roles"]
    try:
        run.section("roleDefinitions", run.client.all("/roleManagement/directory/roleDefinitions"))
        run.section(
            "roleAssignments",
            run.client.all(
                "/roleManagement/directory/roleAssignments"
                "?$select=id,principalId,roleDefinitionId,directoryScopeId"
            ),
        )
    except GraphError as error:
        run.missing("roles", permission, error)
        return False
    if has_p2 is False:
        run.raw["unknowns"]["pim"] = PIM_NO_LICENCE
        return True
    try:
        run.section(
            "roleEligibilitySchedules",
            run.client.all("/roleManagement/directory/roleEligibilitySchedules"),
        )
    except GraphError as error:
        if error.is_licence_problem:
            run.raw["unknowns"]["pim"] = PIM_NO_LICENCE
        else:
            run.missing("roleEligibility", permission, error)
            run.raw["unknowns"]["pim"] = "PIM eligibility couldn't be read, so it is unknown."
    return True


def _per_object(run: _Run, path: str) -> list[dict[str, Any]] | None:
    """A per-object list; None when the object vanished during collection."""
    try:
        return run.client.all(path)
    except GraphError as error:
        if error.status == 404:
            return None
        raise


def _groups(run: _Run) -> None:
    permission = PERMISSIONS["groups"]
    try:
        groups = run.client.all(
            "/groups?$select=id,displayName,createdDateTime,securityEnabled,mailEnabled,"
            "groupTypes,isAssignableToRole&$top=999"
        )
        members: dict[str, list[dict[str, Any]]] = {}
        owners: dict[str, list[dict[str, Any]]] = {}
        for group in groups:
            group_id = str(group.get("id") or "")
            if not group_id:
                continue
            found = _per_object(run, f"/groups/{group_id}/members?$select=id&$top=999")
            if found is not None:
                members[group_id] = found
            found = _per_object(run, f"/groups/{group_id}/owners?$select=id")
            if found is not None:
                owners[group_id] = found
    except GraphError as error:
        run.missing("groups", permission, error)
        return
    run.section("groups", groups)
    run.section("groupMembers", members)
    run.section("groupOwners", owners)


def _apps(run: _Run) -> None:
    permission = PERMISSIONS["apps"]
    try:
        sps = run.client.all(
            "/servicePrincipals?$select=id,appId,displayName,accountEnabled,"
            "servicePrincipalType,appOwnerOrganizationId,appRoles,passwordCredentials,"
            "keyCredentials&$top=999"
        )
        apps = run.client.all(
            "/applications?$select=id,appId,displayName,createdDateTime,"
            "passwordCredentials,keyCredentials&$top=999"
        )
        owners: dict[str, list[dict[str, Any]]] = {}
        for app in apps:
            app_id = str(app.get("id") or "")
            found = (
                _per_object(run, f"/applications/{app_id}/owners?$select=id") if app_id else None
            )
            if found is not None:
                owners[app_id] = found
        assignments: dict[str, list[dict[str, Any]]] = {}
        for sp in sps:
            sp_id = str(sp.get("id") or "")
            found = (
                _per_object(run, f"/servicePrincipals/{sp_id}/appRoleAssignments")
                if sp_id
                else None
            )
            if found:
                assignments[sp_id] = found
    except GraphError as error:
        run.missing("apps", permission, error)
        return
    run.section("servicePrincipals", sps)
    run.section("applications", apps)
    run.section("applicationOwners", owners)
    run.section("appRoleAssignments", assignments)
