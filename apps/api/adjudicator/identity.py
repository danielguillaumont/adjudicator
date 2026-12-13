"""Identity snapshots: normalisation and diff. Pure: no database, no network.

A raw snapshot is what ``identity_collect`` gathered from Microsoft Graph (see
``docs/identity.md``). ``normalise`` turns it into principals, resources and
access grants; ``diff`` compares the grants of two snapshots.

Raw object IDs stay inside this module's output so later phases can act on
them, but every label meant for display is redacted here:

- users and guests are shown by their UPN token (``user-3f9a…``), the same
  token Maester and ScubaGear details get, so the two can be cross-referenced;
- object IDs are shown as ``id-…`` tokens;
- group and app names are kept readable, with any UPN, GUID or IP inside them
  replaced.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final, Literal

from adjudicator.redaction import redact, token

PrincipalKind = Literal["member", "guest", "service_principal", "group"]
ResourceKind = Literal["directory_role", "group", "app_role", "oauth_scope"]
AssignmentType = Literal[
    "active", "eligible", "member", "owner", "app_permission", "delegated_grant"
]

RAW_SCHEMA: Final = "adjudicator.graph-identity.v1"
MICROSOFT_GRAPH_APP_ID: Final = "00000003-0000-0000-c000-000000000000"

# Built-in Entra roles Microsoft labels "Privileged" (permissions reference,
# checked 2026-11-30). A role definition that reports ``isPrivileged`` wins.
PRIVILEGED_ROLE_TEMPLATES: Final = frozenset(
    {
        "62e90394-69f5-4237-9190-012177145e10",  # Global Administrator
        "e8611ab8-c189-46e8-94e1-60213ab1f814",  # Privileged Role Administrator
        "7be44c8a-adaf-4e2a-84d6-ab2649e08a13",  # Privileged Authentication Administrator
        "194ae4cb-b126-40b2-bd5b-6091b380977d",  # Security Administrator
        "fe930be7-5e62-47db-91af-98c3a49a38b1",  # User Administrator
        "9b895d92-2cd3-44c7-9d02-a6ac2d5ea5c3",  # Application Administrator
        "158c047a-c907-4556-b7ef-446551a6b5f7",  # Cloud Application Administrator
        "b1be1c3e-b65d-4f19-8427-f6fa0d97feb9",  # Conditional Access Administrator
        "c4e39bd9-1100-46d3-8c65-fb160da0071f",  # Authentication Administrator
        "729827e3-9c14-49f7-bb1b-9608f156bbb8",  # Helpdesk Administrator
        "3a2c62db-5318-420d-8d74-23affee5d9d5",  # Intune Administrator
        "f2ef992c-3afb-46b9-b7cf-a126ee74c451",  # Global Reader
        "8ac3fc64-6eca-42ea-9e69-59f4c7b60eb2",  # Hybrid Identity Administrator
    }
)
GLOBAL_ADMIN_TEMPLATE: Final = "62e90394-69f5-4237-9190-012177145e10"

# Microsoft Graph permissions that can read or change every user, mailbox,
# file or the directory itself. Application permissions run with no user.
HIGH_PRIVILEGE_GRAPH_PERMISSIONS: Final = frozenset(
    {
        "Application.ReadWrite.All",
        "AppRoleAssignment.ReadWrite.All",
        "Directory.ReadWrite.All",
        "Domain.ReadWrite.All",
        "Files.ReadWrite.All",
        "Group.ReadWrite.All",
        "GroupMember.ReadWrite.All",
        "Mail.ReadWrite",
        "Mail.Send",
        "Policy.ReadWrite.ConditionalAccess",
        "RoleManagement.ReadWrite.Directory",
        "Sites.FullControl.All",
        "Sites.ReadWrite.All",
        "User.ReadWrite.All",
        "Directory.AccessAsUser.All",
    }
)

SIGN_IN_NONE_RECORDED: Final = "No sign-in recorded by Microsoft Entra."


class RawSnapshotProblem(ValueError):
    """A raw snapshot that can't be normalised, with a message that says why."""


@dataclass(frozen=True)
class PrincipalRecord:
    object_id: str
    kind: PrincipalKind
    display_name_redacted: str
    upn_redacted: str | None
    enabled: bool | None
    created_at: datetime | None
    last_sign_in: datetime | None
    sign_in_unknown_reason: str | None
    home_domain: str | None
    attributes: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        """The label shown for this principal everywhere: stable across snapshots."""
        return self.upn_redacted or self.display_name_redacted


@dataclass(frozen=True)
class ResourceRecord:
    resource_key: str
    kind: ResourceKind
    display_name: str
    privileged: bool
    attributes: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GrantRecord:
    principal_object_id: str
    resource_key: str
    assignment_type: AssignmentType
    scope: str
    fingerprint: str
    attributes: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Normalised:
    taken_at: datetime
    principals: list[PrincipalRecord]
    resources: list[ResourceRecord]
    grants: list[GrantRecord]
    missing: list[dict[str, str]]
    unknowns: dict[str, str]
    # Grants that point at objects the snapshot doesn't hold (devices, contacts,
    # deleted objects). Counted, so the total is honest.
    unresolved: int
    # Raw Graph identifiers per grant fingerprint, for remediation only: the
    # assignment, group or permission grant to remove. Never stored in grant
    # attributes (that would change state hashes) and never sent by the API.
    locators: dict[str, dict[str, str]] = field(default_factory=dict)

    @property
    def complete(self) -> bool:
        return not self.missing

    def counts(self) -> dict[str, int]:
        kinds = dict.fromkeys(("member", "guest", "service_principal", "group"), 0)
        for principal in self.principals:
            kinds[principal.kind] += 1
        privileged = {r.resource_key for r in self.resources if r.privileged}
        return {
            "members": kinds["member"],
            "guests": kinds["guest"],
            "servicePrincipals": kinds["service_principal"],
            "groups": kinds["group"],
            "grants": len(self.grants),
            "privilegedGrants": sum(1 for g in self.grants if g.resource_key in privileged),
            "globalAdmins": sum(
                1
                for g in self.grants
                if g.resource_key == f"role:{GLOBAL_ADMIN_TEMPLATE}"
                and g.assignment_type in ("active", "eligible")
            ),
            "unresolved": self.unresolved,
        }


def grant_fingerprint(
    principal_object_id: str, resource_key: str, assignment_type: str, scope: str
) -> str:
    """sha256 of (principal, resource, assignment type, scope): BUILD_PLAN §4."""
    material = "\n".join((principal_object_id.lower(), resource_key, assignment_type, scope))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    # Graph uses 0001-01-01 for "never"; treat anything before 1990 as no value.
    return None if parsed.year < 1990 else parsed.astimezone(UTC)


def _domain(value: Any) -> str | None:
    if not isinstance(value, str) or "@" not in value:
        return None
    return value.rsplit("@", 1)[1].lower() or None


def guest_home_domain(user: Mapping[str, Any]) -> str | None:
    """A guest's own domain: from ``mail``, else from ``name_domain#EXT#@tenant``."""
    domain = _domain(user.get("mail"))
    if domain:
        return domain
    upn = str(user.get("userPrincipalName") or "")
    if "#EXT#" in upn:
        local = upn.split("#EXT#", 1)[0]
        if "_" in local:
            return local.rsplit("_", 1)[1].lower() or None
    return None


def _latest_sign_in(activity: Mapping[str, Any] | None) -> datetime | None:
    if not activity:
        return None
    moments = [
        parse_time(activity.get(name))
        for name in (
            "lastSignInDateTime",
            "lastNonInteractiveSignInDateTime",
            "lastSuccessfulSignInDateTime",
        )
    ]
    found = [moment for moment in moments if moment is not None]
    return max(found) if found else None


def _items(raw: Mapping[str, Any], section: str) -> list[dict[str, Any]]:
    value = raw.get("sections", {}).get(section)
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _by_id(raw: Mapping[str, Any], section: str) -> dict[str, list[dict[str, Any]]]:
    value = raw.get("sections", {}).get(section)
    if not isinstance(value, dict):
        return {}
    return {
        str(key): [item for item in items if isinstance(item, dict)]
        for key, items in value.items()
        if isinstance(items, list)
    }


def _credentials(*objects: Mapping[str, Any]) -> list[dict[str, str | None]]:
    out: list[dict[str, str | None]] = []
    for obj in objects:
        for kind, prop in (("secret", "passwordCredentials"), ("certificate", "keyCredentials")):
            for credential in obj.get(prop) or []:
                if not isinstance(credential, dict):
                    continue
                end = parse_time(credential.get("endDateTime"))
                start = parse_time(credential.get("startDateTime"))
                out.append(
                    {
                        "type": kind,
                        "startDateTime": start.isoformat() if start else None,
                        "endDateTime": end.isoformat() if end else None,
                    }
                )
    out.sort(key=lambda c: (c["endDateTime"] or "", c["type"] or ""))
    return out


def normalise(raw: Mapping[str, Any], salt: str) -> Normalised:
    """Turn a raw Graph snapshot into principals, resources and grants."""
    if raw.get("schema") != RAW_SCHEMA:
        raise RawSnapshotProblem(
            f"This isn't an identity snapshot (expected schema {RAW_SCHEMA!r})."
        )
    taken_at = parse_time(raw.get("takenAt"))
    if taken_at is None:
        raise RawSnapshotProblem("The snapshot has no valid takenAt time.")
    if not salt:
        raise ValueError("A redaction salt is required.")
    unknowns = {str(k): str(v) for k, v in (raw.get("unknowns") or {}).items()}
    missing = [
        {str(k): str(v) for k, v in item.items()}
        for item in raw.get("missing") or []
        if isinstance(item, dict)
    ]
    sign_in_tenant_reason = unknowns.get("signInActivity")

    principals: dict[str, PrincipalRecord] = {}

    for user in _items(raw, "users"):
        object_id = str(user.get("id") or "")
        if not object_id:
            continue
        guest = str(user.get("userType") or "").lower() == "guest"
        upn = str(user.get("userPrincipalName") or "")
        last = _latest_sign_in(user.get("signInActivity"))
        if sign_in_tenant_reason:
            reason: str | None = sign_in_tenant_reason
            last = None
        else:
            reason = None if last else SIGN_IN_NONE_RECORDED
        principals[object_id] = PrincipalRecord(
            object_id=object_id,
            kind="guest" if guest else "member",
            display_name_redacted=token("name", str(user.get("displayName") or upn), salt),
            upn_redacted=token("user", upn, salt) if upn else None,
            enabled=user.get("accountEnabled")
            if isinstance(user.get("accountEnabled"), bool)
            else None,
            created_at=parse_time(user.get("createdDateTime")),
            last_sign_in=last,
            sign_in_unknown_reason=reason,
            home_domain=guest_home_domain(user) if guest else _domain(upn),
            attributes={"userType": "Guest" if guest else "Member"},
        )

    groups = _items(raw, "groups")
    for group in groups:
        object_id = str(group.get("id") or "")
        if not object_id:
            continue
        principals[object_id] = PrincipalRecord(
            object_id=object_id,
            kind="group",
            display_name_redacted=redact(str(group.get("displayName") or "Unnamed group"), salt),
            upn_redacted=None,
            enabled=None,
            created_at=parse_time(group.get("createdDateTime")),
            last_sign_in=None,
            sign_in_unknown_reason=None,
            home_domain=None,
            attributes={
                "roleAssignable": bool(group.get("isAssignableToRole")),
                "securityEnabled": bool(group.get("securityEnabled")),
            },
        )

    applications = {str(a.get("appId")): a for a in _items(raw, "applications") if a.get("appId")}
    app_owners = _by_id(raw, "applicationOwners")
    service_principals = _items(raw, "servicePrincipals")
    sp_by_id = {str(sp.get("id")): sp for sp in service_principals if sp.get("id")}
    for sp in service_principals:
        object_id = str(sp.get("id") or "")
        if not object_id:
            continue
        app_id = str(sp.get("appId") or "")
        application = applications.get(app_id)
        owner_ids = (
            [
                str(o.get("id"))
                for o in app_owners.get(str(application.get("id")), [])
                if o.get("id")
            ]
            if application
            else []
        )
        principals[object_id] = PrincipalRecord(
            object_id=object_id,
            kind="service_principal",
            display_name_redacted=redact(str(sp.get("displayName") or "Unnamed app"), salt),
            upn_redacted=None,
            enabled=sp.get("accountEnabled")
            if isinstance(sp.get("accountEnabled"), bool)
            else None,
            created_at=parse_time((application or {}).get("createdDateTime")),
            last_sign_in=None,
            sign_in_unknown_reason=None,
            home_domain=None,
            attributes={
                "appId": token("id", app_id, salt) if app_id else None,
                "registeredHere": application is not None,
                # Whether the organisation that owns the app is this tenant (v4 M1).
                "homeTenant": (
                    str(sp.get("appOwnerOrganizationId")) == str(raw.get("tenantId"))
                    if sp.get("appOwnerOrganizationId") and raw.get("tenantId")
                    else None
                ),
                "servicePrincipalType": str(sp.get("servicePrincipalType") or ""),
                "owners": sorted(token("id", owner, salt) for owner in owner_ids),
                "credentials": _credentials(sp, application or {}),
            },
        )

    resources: dict[str, ResourceRecord] = {}
    grants: dict[str, GrantRecord] = {}
    locators: dict[str, dict[str, str]] = {}
    unresolved = 0

    def add_grant(
        principal_id: str,
        resource: ResourceRecord,
        assignment_type: AssignmentType,
        scope: str,
        attributes: dict[str, Any] | None = None,
        locator: dict[str, str] | None = None,
    ) -> None:
        nonlocal unresolved
        if principal_id not in principals:
            unresolved += 1
            return
        resources.setdefault(resource.resource_key, resource)
        fp = grant_fingerprint(principal_id, resource.resource_key, assignment_type, scope)
        if locator and fp not in grants:
            locators[fp] = {k: v for k, v in locator.items() if v}
        grants.setdefault(
            fp,
            GrantRecord(
                principal_object_id=principal_id,
                resource_key=resource.resource_key,
                assignment_type=assignment_type,
                scope=scope,
                fingerprint=fp,
                attributes=attributes or {},
            ),
        )

    # Directory roles: active assignments and (with P2) eligible ones.
    definitions = {str(d.get("id")): d for d in _items(raw, "roleDefinitions") if d.get("id")}

    def role_resource(definition_id: str) -> ResourceRecord:
        definition = definitions.get(definition_id, {})
        template = str(definition.get("templateId") or definition_id)
        privileged = definition.get("isPrivileged")
        return ResourceRecord(
            resource_key=f"role:{template}",
            kind="directory_role",
            display_name=redact(str(definition.get("displayName") or "Unknown role"), salt),
            privileged=bool(privileged)
            if isinstance(privileged, bool)
            else template in PRIVILEGED_ROLE_TEMPLATES,
            attributes={"builtIn": bool(definition.get("isBuiltIn", True))},
        )

    def scope_label(directory_scope: Any) -> str:
        value = str(directory_scope or "/")
        return "/" if value == "/" else redact(value, salt)

    for assignment in _items(raw, "roleAssignments"):
        add_grant(
            str(assignment.get("principalId") or ""),
            role_resource(str(assignment.get("roleDefinitionId") or "")),
            "active",
            scope_label(assignment.get("directoryScopeId")),
            locator={"roleAssignmentId": str(assignment.get("id") or "")},
        )
    for schedule in _items(raw, "roleEligibilitySchedules"):
        expiry = parse_time(
            ((schedule.get("scheduleInfo") or {}).get("expiration") or {}).get("endDateTime")
        )
        add_grant(
            str(schedule.get("principalId") or ""),
            role_resource(str(schedule.get("roleDefinitionId") or "")),
            "eligible",
            scope_label(schedule.get("directoryScopeId")),
            {"expires": expiry.isoformat() if expiry else None},
            locator={
                "roleDefinitionId": str(schedule.get("roleDefinitionId") or ""),
                "directoryScopeId": str(schedule.get("directoryScopeId") or "/"),
            },
        )

    # Groups: membership and ownership. A group that can hold roles is privileged.
    members = _by_id(raw, "groupMembers")
    owners = _by_id(raw, "groupOwners")
    role_holders = {g.principal_object_id for g in grants.values()}
    for group in groups:
        group_id = str(group.get("id") or "")
        if not group_id:
            continue
        resource = ResourceRecord(
            resource_key=f"group:{group_id}",
            kind="group",
            display_name=principals[group_id].display_name_redacted,
            privileged=bool(group.get("isAssignableToRole")) or group_id in role_holders,
            attributes={"key": token("id", group_id, salt)},
        )
        resources.setdefault(resource.resource_key, resource)
        group_locator = {
            "groupId": group_id,
            "roleAssignable": "true" if group.get("isAssignableToRole") else "",
        }
        for member in members.get(group_id, []):
            add_grant(str(member.get("id") or ""), resource, "member", "/", locator=group_locator)
        for owner in owners.get(group_id, []):
            add_grant(str(owner.get("id") or ""), resource, "owner", "/", locator=group_locator)

    # App permissions (application) and delegated grants.
    def resource_name(resource_sp_id: str) -> tuple[str, bool]:
        sp = sp_by_id.get(resource_sp_id, {})
        name = redact(str(sp.get("displayName") or "Unknown API"), salt)
        return name, str(sp.get("appId") or "") == MICROSOFT_GRAPH_APP_ID

    app_role_values: dict[tuple[str, str], str] = {}
    for sp in service_principals:
        for role in sp.get("appRoles") or []:
            if isinstance(role, dict) and role.get("id"):
                app_role_values[(str(sp.get("id")), str(role["id"]))] = str(role.get("value") or "")

    for client_id, assignments in sorted(_by_id(raw, "appRoleAssignments").items()):
        for assignment in assignments:
            resource_sp = str(assignment.get("resourceId") or "")
            role_id = str(assignment.get("appRoleId") or "")
            value = app_role_values.get((resource_sp, role_id)) or "Default access"
            api_name, is_graph = resource_name(resource_sp)
            add_grant(
                str(assignment.get("principalId") or client_id),
                ResourceRecord(
                    resource_key=f"app_role:{resource_sp}:{role_id}",
                    kind="app_role",
                    display_name=f"{api_name}: {value}",
                    privileged=is_graph and value in HIGH_PRIVILEGE_GRAPH_PERMISSIONS,
                    attributes={"permission": value, "api": api_name},
                ),
                "app_permission",
                "/",
                {"granted": _iso(parse_time(assignment.get("createdDateTime")))},
                locator={
                    "resourceId": resource_sp,
                    "appRoleAssignmentId": str(assignment.get("id") or ""),
                },
            )

    for grant in _items(raw, "oauth2PermissionGrants"):
        resource_sp = str(grant.get("resourceId") or "")
        api_name, is_graph = resource_name(resource_sp)
        consent = str(grant.get("consentType") or "")
        user_id = str(grant.get("principalId") or "")
        scope = "all users" if consent == "AllPrincipals" else token("id", user_id, salt)
        for value in sorted(set(str(grant.get("scope") or "").split())):
            add_grant(
                str(grant.get("clientId") or ""),
                ResourceRecord(
                    resource_key=f"oauth_scope:{resource_sp}:{value}",
                    kind="oauth_scope",
                    display_name=f"{api_name}: {value} (delegated)",
                    privileged=is_graph and value in HIGH_PRIVILEGE_GRAPH_PERMISSIONS,
                    attributes={"permission": value, "api": api_name},
                ),
                "delegated_grant",
                scope,
                {"consentType": consent},
                locator={
                    "grantId": str(grant.get("id") or ""),
                    "scope": " ".join(str(grant.get("scope") or "").split()),
                    "value": value,
                },
            )

    return Normalised(
        taken_at=taken_at,
        principals=sorted(principals.values(), key=lambda p: (p.kind, p.key)),
        resources=sorted(
            resources.values(), key=lambda r: (r.kind, r.display_name, r.resource_key)
        ),
        grants=sorted(grants.values(), key=lambda g: g.fingerprint),
        missing=missing,
        unknowns=unknowns,
        unresolved=unresolved,
        locators=locators,
    )


def _iso(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment else None


# -------------------------------------------------------------------- diff


@dataclass(frozen=True)
class GrantChange:
    change: Literal["added", "removed"]
    fingerprint: str


def diff(before: Iterable[str], after: Iterable[str]) -> list[GrantChange]:
    """Grants added and removed between two snapshots, by fingerprint.

    A changed assignment (another scope, another type) has another fingerprint,
    so it shows as one removed and one added: nothing is silently merged.
    """
    old, new = set(before), set(after)
    return [GrantChange("removed", fp) for fp in sorted(old - new)] + [
        GrantChange("added", fp) for fp in sorted(new - old)
    ]


_ID_KEYS: Final = frozenset(
    {"id", "principalId", "clientId", "resourceId", "appId", "userPrincipalName", "mail"}
)


def raw_values(raw: Mapping[str, Any]) -> set[str]:
    """Every identifying value in a raw snapshot: object IDs, app IDs, UPNs, mail
    addresses and user display names.

    Used by tests to prove none of them leaves the API.
    """
    found: set[str] = set()

    def walk(value: Any, *, users: bool) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if _looks_like_guid(str(key)):
                    found.add(str(key))
                if (
                    isinstance(item, str)
                    and item
                    and (key in _ID_KEYS or (users and key == "displayName"))
                ):
                    found.add(item)
                else:
                    walk(item, users=users)
        elif isinstance(value, list):
            for item in value:
                walk(item, users=users)

    for name, section in (raw.get("sections") or {}).items():
        walk(section, users=name == "users")
    return found


def _looks_like_guid(value: str) -> bool:
    parts = value.split("-")
    return len(value) == 36 and [len(p) for p in parts] == [8, 4, 4, 4, 12]


def privileged_principals(normalised: Normalised) -> Sequence[str]:
    """Object IDs holding any privileged grant (helper for summaries)."""
    privileged = {r.resource_key for r in normalised.resources if r.privileged}
    return sorted(
        {g.principal_object_id for g in normalised.grants if g.resource_key in privileged}
    )
