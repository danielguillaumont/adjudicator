"""Excommunication (approved revocations), pure rules: guardrails, requests and the script.

All identifiers are fictional. The PowerShell tests run the generated script
with the Microsoft Graph cmdlets replaced by local stubs: nothing is sent.
"""

from __future__ import annotations

import os
import shutil
import subprocess  # nosec B404 - runs PowerShell on a local test script only
from datetime import UTC, datetime
from pathlib import Path

import pytest

from adjudicator.access_review import GLOBAL_ADMIN_KEY
from adjudicator.remediation import (
    BLOCK_BREAK_GLASS,
    BLOCK_LAST_GLOBAL_ADMIN,
    BLOCK_NO_LOCATOR,
    BLOCK_OPERATOR,
    BLOCK_UNSAFE,
    GraphRequest,
    Guard,
    LatestGrant,
    PlannedRevocation,
    RevokeItem,
    Target,
    UnsafeRequest,
    check_request,
    global_admin_removals,
    permissions_for,
    plan,
    plan_hash,
    render_script,
    request_for,
    verification,
)

GOLDEN = Path(__file__).parent / "golden" / "remediation-script.ps1"
TENANT_GUID = "0f5b6a1e-7c2d-4e8f-9a3b-1c2d3e4f5a6b"  # fictional
GA = GLOBAL_ADMIN_KEY
HELPDESK = "role:729827e3-9c14-49f7-bb1b-9608f156bbb8"
NAMES = {
    GA: "Global Administrator",
    HELPDESK: "Helpdesk Administrator",
    "group:00000000-0000-4000-8000-000000000009": "Reception",
    "group:old": "Partner - old vendor",
    "app_role:x": "Microsoft Graph: Sites.FullControl.All",
    "oauth_scope:api:Mail.Send": "Microsoft Graph: Mail.Send (delegated)",
}


def oid(n: int) -> str:
    """A fictional object ID."""
    return f"00000000-0000-4000-8000-{n:012d}"


def grant(
    fp: str,
    principal: int,
    resource: str,
    kind: str = "active",
    *,
    principal_kind: str = "member",
    enabled: bool | None = True,
    **locator: str,
) -> LatestGrant:
    if not locator and kind == "active":
        locator = {"roleAssignmentId": f"ra-{fp}"}
    return LatestGrant(fp, oid(principal), principal_kind, enabled, resource, kind, locator)


def item(fp: str, principal: int, resource: str = GA, kind: str = "active") -> RevokeItem:
    return RevokeItem(
        item_id=f"item-{fp}",
        fingerprint=fp,
        principal_object_id=oid(principal),
        principal_label=f"user-{principal:04d}",
        resource_name=NAMES.get(resource, resource),
        resource_key=resource,
        assignment_type=kind,
        decided_by="IT lead",
        decided_at=datetime(2026, 10, 16, 10, tzinfo=UTC),
        justification="No longer needed.",
    )


def latest(*grants: LatestGrant) -> dict[str, LatestGrant]:
    return {g.fingerprint: g for g in grants}


# ----------------------------------------------------------------- guardrails


def test_break_glass_accounts_are_never_touched() -> None:
    grants = latest(grant("a", 1, GA), grant("b", 2, GA), grant("c", 3, GA))
    planned = plan([item("a", 1)], grants, Guard(break_glass=frozenset({oid(1)})))
    assert planned[0].blocked == BLOCK_BREAK_GLASS
    assert not planned[0].runnable


def test_the_operator_never_acts_on_their_own_account() -> None:
    grants = latest(grant("a", 1, GA), grant("b", 2, GA))
    planned = plan([item("a", 1)], grants, Guard(operator_object_id=oid(1).upper()))
    assert planned[0].blocked == BLOCK_OPERATOR


def test_the_last_global_admin_is_never_removed() -> None:
    grants = latest(grant("a", 1, GA), grant("h", 2, HELPDESK))
    planned = plan([item("a", 1)], grants, Guard())
    assert planned[0].blocked == BLOCK_LAST_GLOBAL_ADMIN


def test_removing_every_global_admin_together_is_blocked_for_all() -> None:
    grants = latest(grant("a", 1, GA), grant("b", 2, GA))
    planned = plan([item("a", 1), item("b", 2)], grants, Guard())
    assert [p.blocked for p in planned] == [BLOCK_LAST_GLOBAL_ADMIN] * 2


def test_removing_one_of_two_global_admins_is_allowed() -> None:
    grants = latest(grant("a", 1, GA), grant("b", 2, GA))
    planned = plan([item("a", 1)], grants, Guard())
    assert planned[0].runnable
    assert global_admin_removals(planned) == [oid(1)]


def test_a_disabled_global_admin_does_not_count_as_remaining() -> None:
    grants = latest(grant("a", 1, GA), grant("b", 2, GA, enabled=False))
    planned = plan([item("a", 1)], grants, Guard())
    assert planned[0].blocked == BLOCK_LAST_GLOBAL_ADMIN
    # Removing the disabled one is fine: an enabled Global Admin remains.
    assert plan([item("b", 2)], grants, Guard())[0].runnable


def test_global_admin_through_a_group_counts_and_is_protected() -> None:
    group = 50
    grants = latest(
        grant("a", 1, GA),
        grant("g", group, GA, principal_kind="group"),
        grant("m", 2, f"group:{oid(group)}", "member", groupId=oid(group), roleAssignable="true"),
    )
    # User 2 still holds the role through the group, so user 1's removal is fine.
    assert plan([item("a", 1)], grants, Guard())[0].runnable
    # Removing user 1 and user 2's membership together would leave nobody.
    both = plan([item("a", 1), item("m", 2, f"group:{oid(group)}", "member")], grants, Guard())
    assert [p.blocked for p in both] == [BLOCK_LAST_GLOBAL_ADMIN] * 2


def test_a_blocked_global_admin_removal_does_not_count_as_removed() -> None:
    grants = latest(grant("a", 1, GA), grant("b", 2, GA))
    planned = plan([item("a", 1), item("b", 2)], grants, Guard(break_glass=frozenset({oid(2)})))
    assert planned[0].runnable  # user 2 is break-glass, stays, so user 1 can go
    assert planned[1].blocked == BLOCK_BREAK_GLASS


def test_without_identifiers_nothing_is_guessed() -> None:
    grants = latest(grant("a", 1, GA, roleAssignmentId=""), grant("b", 2, GA))
    planned = plan([item("a", 1)], grants, Guard())
    assert planned[0].blocked == BLOCK_NO_LOCATOR


def test_a_grant_already_gone_needs_nothing() -> None:
    planned = plan([item("a", 1)], latest(grant("b", 2, GA)), Guard())
    assert planned[0].gone and planned[0].target is None and not planned[0].blocked


def test_a_forged_identifier_fails_the_safety_check() -> None:
    forged = grant("m", 2, "group:g", "member", groupId="g/../../users/" + oid(2))
    planned = plan([item("m", 2, "group:g", "member")], latest(forged), Guard())
    assert planned[0].blocked == BLOCK_UNSAFE


# --------------------------------------------------------------- never delete


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("DELETE", f"/users/{oid(1)}", None),
        ("PATCH", f"/users/{oid(1)}", {"accountEnabled": False}),
        ("DELETE", f"/groups/{oid(9)}", None),
        ("DELETE", f"/groups/{oid(9)}/members/{oid(1)}", None),  # without $ref
        ("DELETE", f"/servicePrincipals/{oid(9)}", None),
        ("DELETE", f"/applications/{oid(9)}", None),
        ("DELETE", "/directory/deletedItems/x", None),
        ("POST", f"/users/{oid(1)}/revokeSignInSessions", {}),
        ("PATCH", "/oauth2PermissionGrants/abc", {"scope": "User.Read", "clientId": "x"}),
        ("PATCH", "/oauth2PermissionGrants/abc", {"scope": " "}),
        ("DELETE", "/oauth2PermissionGrants/abc", {"scope": "x"}),
        (
            "POST",
            "/roleManagement/directory/roleEligibilityScheduleRequests",
            {
                "action": "adminAssign",
                "principalId": oid(1),
                "roleDefinitionId": "r",
                "directoryScopeId": "/",
                "justification": "x",
            },
        ),
    ],
)
def test_only_allow_listed_changes_can_be_sent(
    method: str, path: str, body: dict[str, object] | None
) -> None:
    with pytest.raises(UnsafeRequest):
        check_request(GraphRequest(method, path, body))  # type: ignore[arg-type]


def every_target() -> list[Target]:
    return [
        Target("remove_role_assignment", oid(1), {"roleAssignmentId": "ra1"}),
        Target(
            "remove_role_eligibility",
            oid(1),
            {"roleDefinitionId": "62e90394-69f5-4237-9190-012177145e10", "directoryScopeId": "/"},
        ),
        Target("remove_group_member", oid(2), {"groupId": oid(9)}),
        Target("remove_group_owner", oid(2), {"groupId": oid(9)}),
        Target(
            "remove_app_role_assignment",
            oid(3),
            {"resourceId": oid(8), "appRoleAssignmentId": "x1"},
        ),
        Target("reduce_delegated_grant", oid(4), {"grantId": "g1", "scope": "User.Read"}),
        Target("remove_delegated_grant", oid(4), {"grantId": "g1"}),
    ]


def test_every_action_is_one_allow_listed_request_and_none_deletes_an_object() -> None:
    requests = [request_for(t) for t in every_target()]
    for request in requests:
        check_request(request)
        assert not request.path.startswith(("/users", "/applications"))
        if request.path.startswith("/groups/"):
            assert request.path.endswith("/$ref")
    assert [r.method for r in requests] == [
        "DELETE",
        "POST",
        "DELETE",
        "DELETE",
        "DELETE",
        "PATCH",
        "DELETE",
    ]
    assert requests[1].body is not None and requests[1].body["action"] == "adminRemove"


# ------------------------------------------------------------ delegated grants


def delegated(fp: str, value: str, scope: str = "User.Read Files.Read Mail.Send") -> LatestGrant:
    return grant(
        fp,
        7,
        f"oauth_scope:api:{value}",
        "delegated_grant",
        principal_kind="service_principal",
        grantId="grant-1",
        scope=scope,
        value=value,
    )


def test_revoking_one_delegated_scope_keeps_the_others() -> None:
    grants = latest(delegated("d1", "Mail.Send"), delegated("d2", "User.Read"))
    planned = plan([item("d1", 7, "oauth_scope:api:Mail.Send", "delegated_grant")], grants, Guard())
    target = planned[0].target
    assert target is not None and target.action == "reduce_delegated_grant"
    assert target.ids["scope"] == "User.Read Files.Read"


def test_revoking_every_delegated_scope_removes_the_grant() -> None:
    grants = latest(
        delegated("d1", "Mail.Send", "User.Read Mail.Send"),
        delegated("d2", "User.Read", "User.Read Mail.Send"),
    )
    planned = plan(
        [
            item("d1", 7, "oauth_scope:api:Mail.Send", "delegated_grant"),
            item("d2", 7, "oauth_scope:api:User.Read", "delegated_grant"),
        ],
        grants,
        Guard(),
    )
    assert {p.target.action for p in planned if p.target} == {"remove_delegated_grant"}


def test_a_blocked_delegated_scope_is_kept_in_the_grant() -> None:
    grants = latest(delegated("d1", "Mail.Send"), delegated("d2", "User.Read"))
    planned = plan(
        [
            item("d1", 7, "oauth_scope:api:Mail.Send", "delegated_grant"),
        ],
        grants,
        Guard(break_glass=frozenset({oid(7)})),
    )
    assert planned[0].blocked == BLOCK_BREAK_GLASS


# ------------------------------------------------------- permissions and hash


def test_permissions_are_the_least_privileged_for_the_plan() -> None:
    targets = every_target()
    assert permissions_for(targets[2:3]) == ["GroupMember.ReadWrite.All"]
    assert permissions_for([targets[1]]) == ["RoleEligibilitySchedule.ReadWrite.Directory"]
    role_group = Target(
        "remove_group_member", oid(2), {"groupId": oid(9), "roleAssignable": "true"}
    )
    assert permissions_for([role_group]) == [
        "GroupMember.ReadWrite.All",
        "RoleManagement.ReadWrite.Directory",
    ]
    assert permissions_for(targets) == [
        "AppRoleAssignment.ReadWrite.All",
        "DelegatedPermissionGrant.ReadWrite.All",
        "Group.ReadWrite.All",
        "GroupMember.ReadWrite.All",
        "RoleManagement.ReadWrite.Directory",
    ]


def test_the_plan_hash_pins_the_requests() -> None:
    grants = latest(grant("a", 1, GA), grant("b", 2, GA))
    first = plan([item("a", 1)], grants, Guard())
    assert plan_hash(first) == plan_hash(plan([item("a", 1)], grants, Guard()))
    moved = latest(grant("a", 1, GA, roleAssignmentId="ra-new"), grant("b", 2, GA))
    assert plan_hash(first) != plan_hash(plan([item("a", 1)], moved, Guard()))
    blocked = plan([item("a", 1)], grants, Guard(break_glass=frozenset({oid(1)})))
    assert plan_hash(first) != plan_hash(blocked)


def test_verification_never_assumes() -> None:
    assert verification(present=False) == "verified"
    assert verification(present=True) == "not_observed"


# ---------------------------------------------------------------- the script


def golden_plan() -> list[PlannedRevocation]:
    grants = latest(
        grant("a", 1, GA),
        grant("b", 2, GA),
        grant("bg", 3, GA),
        grant("m", 4, f"group:{oid(9)}", "member", groupId=oid(9)),
        grant("o", 4, f"group:{oid(9)}", "owner", groupId=oid(9)),
        grant(
            "p",
            5,
            "app_role:x",
            "app_permission",
            principal_kind="service_principal",
            resourceId=oid(8),
            appRoleAssignmentId="ara-1",
        ),
        delegated("d1", "Mail.Send"),
        grant(
            "e",
            6,
            HELPDESK,
            "eligible",
            roleDefinitionId="729827e3-9c14-49f7-bb1b-9608f156bbb8",
            directoryScopeId="/",
        ),
    )
    items = [
        item("a", 1),
        item("bg", 3),
        item("m", 4, f"group:{oid(9)}", "member"),
        item("o", 4, f"group:{oid(9)}", "owner"),
        item("p", 5, "app_role:x", "app_permission"),
        item("d1", 7, "oauth_scope:api:Mail.Send", "delegated_grant"),
        item("e", 6, HELPDESK, "eligible"),
        item("gone", 10, "group:old", "member"),
    ]
    return plan(items, grants, Guard(break_glass=frozenset({oid(3)})))


def script() -> str:
    return render_script(
        golden_plan(),
        campaign_name="Autumn access review",
        tenant_name="Harbourline Dental Group (fictional)",
        tenant_guid=TENANT_GUID,
        tenant_domain="harbourline.example",
        completed_at=datetime(2026, 10, 20, 16, tzinfo=UTC),
        generated_at=datetime(2026, 11, 30, 9, tzinfo=UTC),
    )


def test_the_script_matches_the_golden_file() -> None:
    text = script()
    if os.environ.get("ADJ_UPDATE_GOLDEN") == "1":  # pragma: no cover - maintainer aid
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(text, encoding="utf-8", newline="\n")
    assert text == GOLDEN.read_text(encoding="utf-8")


def test_the_script_has_one_commented_block_per_decision_and_supports_whatif() -> None:
    text = script()
    assert "[CmdletBinding(SupportsShouldProcess = $true)]" in text
    assert text.count("# Revoke: ") == 8
    assert text.count("Invoke-Revocation -Number") == 6
    assert "# NOT INCLUDED. Break-glass account" in text
    assert "# Already gone in the latest identity snapshot" in text
    assert "Remove-MgUser" not in text and "Remove-MgGroup " not in text
    assert "Remove-MgGroupMemberDirectoryObjectByRef" in text  # by reference only
    assert "$RemovingAdmins = @('" + oid(1) + "')" in text  # the live last-admin check
    assert "Connect-MgGraph -TenantId " + TENANT_GUID in text


def test_hostile_text_cannot_break_out_of_the_script() -> None:
    hostile = RevokeItem(
        item_id="item-x",
        fingerprint="a",
        principal_object_id=oid(1),
        principal_label="user-0001",
        resource_name="Evil'; Remove-MgUser -UserId x; '\n#>",
        resource_key=GA,
        assignment_type="active",
        justification="line one\nRemove-MgUser -UserId x",
    )
    planned = plan([hostile], latest(grant("a", 1, GA), grant("b", 2, GA)), Guard())
    text = render_script(
        planned,
        campaign_name="x",
        tenant_name="t",
        tenant_guid=TENANT_GUID,
        tenant_domain="harbourline.example",
        completed_at=None,
        generated_at=datetime(2026, 11, 30, tzinfo=UTC),
    )
    code = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
    assert not any(line.lstrip().startswith("Remove-MgUser") for line in code)
    assert "-Description 'user-0001 | Evil''; Remove-MgUser -UserId x; '' # >'" in text


# ---------------------------------------------------- the script in PowerShell

POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")
needs_powershell = pytest.mark.skipif(
    POWERSHELL is None, reason="Neither pwsh nor Windows PowerShell is installed."
)

STUBS = r"""
$global:Calls = @()
$global:Me = '__ME__'
$global:Admins = @(__ADMINS__)
function Get-MgContext { [pscustomobject]@{ TenantId = '__TENANT__'; AuthType = 'Delegated' } }
function Invoke-MgGraphRequest { param($Method, $Uri) @{ id = $global:Me } }
function Get-MgRoleManagementDirectoryRoleAssignment {
    param([switch]$All, $Filter)
    $global:Admins | ForEach-Object { [pscustomobject]@{ PrincipalId = $_ } }
}
function Record { param($Name, $Id)
    $global:Calls += "$Name $Id"
    if ($Id -eq '__FAIL__') { throw 'Insufficient privileges to complete the operation.' }
    if ($Id -eq '__GONE__') { throw 'Status: 404 (NotFound) ErrorCode: Request_ResourceNotFound' }
}
function Remove-MgRoleManagementDirectoryRoleAssignment { param($UnifiedRoleAssignmentId)
    Record 'role' $UnifiedRoleAssignmentId }
function New-MgRoleManagementDirectoryRoleEligibilityScheduleRequest { param($BodyParameter)
    Record 'eligible' $BodyParameter.principalId }
function Remove-MgGroupMemberDirectoryObjectByRef { param($GroupId, $DirectoryObjectId)
    Record 'member' $DirectoryObjectId }
function Remove-MgGroupOwnerDirectoryObjectByRef { param($GroupId, $DirectoryObjectId)
    Record 'owner' $DirectoryObjectId }
function Remove-MgServicePrincipalAppRoleAssignedTo {
    param($ServicePrincipalId, $AppRoleAssignmentId)
    Record 'app' $AppRoleAssignmentId }
function Update-MgOauth2PermissionGrant { param($OAuth2PermissionGrantId, $BodyParameter)
    Record 'patch' $BodyParameter.scope }
function Remove-MgOauth2PermissionGrant { param($OAuth2PermissionGrantId)
    Record 'grant' $OAuth2PermissionGrantId }
"""


def run_script(
    tmp_path: Path,
    *,
    whatif: bool = False,
    me: str = "11111111-1111-4111-8111-111111111111",
    admins: tuple[str, ...] = (oid(1), oid(2)),
    tenant: str = TENANT_GUID,
    fail: str = "none",
    gone: str = "none",
) -> tuple[int, str]:
    path = tmp_path / "excommunication.ps1"
    path.write_text(script(), encoding="utf-8-sig")
    stubs = (
        STUBS.replace("__ME__", me)
        .replace("__ADMINS__", ", ".join(f"'{a}'" for a in admins))
        .replace("__TENANT__", tenant)
        .replace("__FAIL__", fail)
        .replace("__GONE__", gone)
    )
    command = (
        stubs
        + "\n$code = 0\n"
        + f"try {{ & '{path}'{' -WhatIf' if whatif else ''}; $code = $LASTEXITCODE }}\n"
        + 'catch { Write-Host "THROWN: $_"; $code = 2 }\n'
        + "Write-Host ('CALLS: ' + ($global:Calls -join '; '))\n"
        + "exit $code\n"
    )
    harness = tmp_path / "harness.ps1"
    harness.write_text(command, encoding="utf-8-sig")
    assert POWERSHELL is not None
    done = subprocess.run(  # nosec B603 - fixed local PowerShell, test input only
        [
            POWERSHELL,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(harness),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    return done.returncode, done.stdout + done.stderr


def calls(output: str) -> list[str]:
    line = next((x for x in output.splitlines() if x.startswith("CALLS:")), "CALLS:")
    return [c for c in line.removeprefix("CALLS:").strip().split("; ") if c]


@needs_powershell
def test_the_script_parses_in_powershell(tmp_path: Path) -> None:
    path = tmp_path / "s.ps1"
    path.write_text(script(), encoding="utf-8-sig")
    check = (
        "$e = $null; [void][System.Management.Automation.Language.Parser]::ParseFile("
        f"'{path}', [ref]$null, [ref]$e); exit $e.Count"
    )
    assert POWERSHELL is not None
    done = subprocess.run(  # nosec B603
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", check],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr


@needs_powershell
def test_the_script_runs_every_block_in_order(tmp_path: Path) -> None:
    code, output = run_script(tmp_path)
    assert code == 0, output
    assert calls(output) == [
        "role ra-a",
        f"member {oid(4)}",
        f"owner {oid(4)}",
        "app ara-1",
        "patch User.Read Files.Read",
        f"eligible {oid(6)}",
    ]
    assert "Not done: none." in output


@needs_powershell
def test_whatif_changes_nothing(tmp_path: Path) -> None:
    code, output = run_script(tmp_path, whatif=True)
    assert code == 0, output
    assert calls(output) == []
    assert "What if" in output


@needs_powershell
def test_the_script_stops_at_the_first_unexpected_error(tmp_path: Path) -> None:
    code, output = run_script(tmp_path, fail=oid(4))
    assert code == 1, output
    assert calls(output) == ["role ra-a", f"member {oid(4)}"]
    assert "Stopped at the first unexpected error." in output
    assert "Done: 1." in output and "Not done: 3, 4, 5, 6, 7." in output


@needs_powershell
def test_already_gone_is_not_an_error(tmp_path: Path) -> None:
    code, output = run_script(tmp_path, gone="ra-a")
    assert code == 0, output
    assert "[1] Already gone" in output
    assert len(calls(output)) == 6


@needs_powershell
def test_the_script_skips_the_operators_own_account(tmp_path: Path) -> None:
    code, output = run_script(tmp_path, me=oid(4))
    assert code == 0, output
    assert f"member {oid(4)}" not in calls(output)
    assert "this is your own account" in output


@needs_powershell
def test_the_script_refuses_the_wrong_tenant(tmp_path: Path) -> None:
    code, output = run_script(tmp_path, tenant="99999999-9999-4999-8999-999999999999")
    assert code != 0
    assert calls(output) == []
    assert "but this script is for" in output


@needs_powershell
def test_the_script_checks_live_that_a_global_admin_remains(tmp_path: Path) -> None:
    code, output = run_script(tmp_path, admins=(oid(1),))
    assert code != 0
    assert calls(output) == []
    assert "would leave no Global Administrator" in output
