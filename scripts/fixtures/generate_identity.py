"""Generate fictional Microsoft Graph recordings for Harbourline's identity story.

Deterministic: the same input always produces byte-identical files.

    python scripts/fixtures/generate_identity.py     # writes fixtures/harbourline-identity

It builds a fictional tenant in memory, serves it through a fake Graph that
behaves like the real one where the collector cares (``$select``, paging with
``@odata.nextLink``, directoryObject members), runs Adjudicator's real
collector against it and records every response. The demo and the tests
replay those recordings. Run it with the API's virtual environment, because it
imports the collector.

The story (day 1 = 2026-09-01; the licence is Microsoft 365 Business Premium,
so sign-in activity is available and PIM is not):

* about 60 members and 20 guests. Some guests haven't signed in for months,
  one has no recorded sign-in at all, and one comes from a domain that no
  longer matches any active partner;
* 6 Global Admins: one is a disabled former IT manager, one is a break-glass
  account;
* 25 groups, including a role-assignable "IT admins" group;
* 12 registered apps: two hold high-privilege Microsoft Graph application
  permissions, one of those has no owner, and one has a client secret that
  expires 9 days after the last snapshot;
* snapshots on days 1, 45 and 88. By day 45 a clinician has joined, a hygienist
  has left (disabled), a dental-lab guest was invited and "Mail automation"
  gained Mail.Send. On day 70 the reception lead is made a Global Admin; by day
  88 another clinician has joined, an orthodontics guest has left the referrals
  group and a receptionist has left.

Every name, domain and identifier is invented. GUIDs are UUIDv5 values in a
fixture-only namespace, so they can't match a real tenant.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import random
import shutil
import sys
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "api"))

import httpx  # noqa: E402
from adjudicator.graph_client import GraphClient  # noqa: E402
from adjudicator.graph_replay import RECORDING_SCHEMA, recording_transport  # noqa: E402
from adjudicator.identity import MICROSOFT_GRAPH_APP_ID  # noqa: E402
from adjudicator.identity_collect import collect  # noqa: E402

DEFAULT_OUT = ROOT / "fixtures" / "harbourline-identity"
NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://harbourline.example/fixtures/identity/v1")
DOMAIN = "harbourline.example"
START = datetime(2026, 9, 1, tzinfo=UTC)
SNAPSHOT_DAYS = (1, 45, 88)
NEW_GLOBAL_ADMIN_DAY = 70
PAGE_SIZE = 40  # small, so the fixtures exercise paging
PARTNER_DOMAINS = (
    "brightsmile-lab.example",
    "harbour-accounting.example",
    "pixelcare-it.example",
    "ortho-referrals.example",
)
FORMER_PARTNER = "oldvendor-imaging.example"

ROLES = {
    "Global Administrator": "62e90394-69f5-4237-9190-012177145e10",
    "Security Administrator": "194ae4cb-b126-40b2-bd5b-6091b380977d",
    "Exchange Administrator": "29232cdf-9323-42fd-ade2-1d097af3e4de",
    "Helpdesk Administrator": "729827e3-9c14-49f7-bb1b-9608f156bbb8",
    "Intune Administrator": "3a2c62db-5318-420d-8d74-23affee5d9d5",
    "Global Reader": "f2ef992c-3afb-46b9-b7cf-a126ee74c451",
    "User Administrator": "fe930be7-5e62-47db-91af-98c3a49a38b1",
}
GRAPH_PERMISSIONS = (
    "User.Read.All",
    "Group.Read.All",
    "Sites.Read.All",
    "Sites.FullControl.All",
    "Directory.ReadWrite.All",
    "Mail.ReadWrite",
    "Mail.Send",
)
FIRST = [
    "Ada",
    "Bram",
    "Cleo",
    "Dara",
    "Eli",
    "Fern",
    "Gus",
    "Hana",
    "Ivo",
    "Jade",
    "Kai",
    "Lena",
    "Milo",
    "Nia",
    "Omar",
    "Pia",
    "Quin",
    "Rosa",
    "Sol",
    "Tess",
    "Uma",
    "Vik",
    "Wren",
    "Xia",
    "Yara",
    "Zeb",
    "Asha",
    "Bo",
    "Cyrus",
    "Dina",
    "Evie",
    "Finn",
    "Gita",
    "Hugo",
    "Iris",
    "Joel",
    "Kira",
    "Luca",
    "Maya",
    "Nils",
    "Opal",
    "Pax",
    "Rhea",
    "Seb",
    "Tia",
    "Ugo",
    "Vera",
    "Wes",
    "Yuki",
    "Zara",
]
LAST = [
    "Ashby",
    "Brook",
    "Calder",
    "Dunmore",
    "Ellery",
    "Fairlie",
    "Garrow",
    "Halden",
    "Inglis",
    "Jarrow",
    "Kestle",
    "Lowther",
    "Marlow",
    "Nesbit",
    "Orrin",
    "Pellow",
    "Quarry",
    "Rendle",
    "Selwood",
    "Tarrant",
    "Upfield",
    "Vance",
    "Wexley",
    "Yarrow",
    "Zennor",
]


def oid(name: str) -> str:
    return str(uuid.uuid5(NAMESPACE, name))


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def day_time(day: int, hour: int = 5, minute: int = 30) -> datetime:
    return START + timedelta(days=day - 1, hours=hour, minutes=minute)


def load_main_story() -> dict[str, Any]:
    """Tenant ID and break-glass accounts come from the main fixture story."""
    spec = importlib.util.spec_from_file_location(
        "fixture_generate", ROOT / "scripts/fixtures/generate.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("Can't load scripts/fixtures/generate.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["fixture_generate"] = module
    spec.loader.exec_module(module)
    ident = module.make_identity(random.Random(module.DEFAULT_SEED))  # noqa: S311
    return {
        "tenant_id": ident.tenant_id,
        "breakglass": [(upn, object_id) for upn, object_id in ident.breakglass],
        "breakglass_group": ident.breakglass_group,
        "contractor": ident.contractor,
        "operator": ident.operator,
    }


# --------------------------------------------------------------- the tenant


@dataclass
class Person:
    key: str
    display_name: str
    upn: str
    object_id: str
    created: datetime
    guest: bool = False
    mail: str | None = None
    # (from day, to day) the account exists; to=None means still there.
    exists: tuple[int, int | None] = (1, None)
    disabled_from: int | None = None
    last_sign_in: datetime | None = None  # fixed (stale) value, else recent
    never_signed_in: bool = False
    groups: dict[str, tuple[int, int | None]] = field(default_factory=dict)

    def present(self, day: int) -> bool:
        start, end = self.exists
        return start <= day and (end is None or day < end)

    def enabled(self, day: int) -> bool:
        return self.disabled_from is None or day < self.disabled_from


def _member(key: str, first: str, last: str, created: datetime, **kw: Any) -> Person:
    local = f"{first}.{last}".lower()
    return Person(
        key=key,
        display_name=f"{first} {last}",
        upn=f"{local}@{DOMAIN}",
        mail=f"{local}@{DOMAIN}",
        object_id=oid(f"user:{key}"),
        created=created,
        **kw,
    )


def _guest(key: str, first: str, last: str, domain: str, created: datetime, **kw: Any) -> Person:
    local = f"{first}.{last}".lower()
    mail = f"{local}@{domain}"
    return Person(
        key=key,
        display_name=f"{first} {last} ({domain.split('.')[0]})",
        upn=f"{local}_{domain}#EXT#@{DOMAIN}",
        mail=mail,
        object_id=oid(f"guest:{key}"),
        created=created,
        guest=True,
        **kw,
    )


@dataclass
class App:
    key: str
    name: str
    owners: list[str]
    app_permissions: dict[str, tuple[int, int | None]]
    delegated: list[tuple[str, str | None]]  # (scopes, user key or None for all users)
    secret_end: datetime | None = None
    certificate_end: datetime | None = None

    @property
    def app_id(self) -> str:
        return oid(f"appid:{self.key}")

    @property
    def application_id(self) -> str:
        return oid(f"application:{self.key}")

    @property
    def sp_id(self) -> str:
        return oid(f"sp:{self.key}")


def build_people(main: dict[str, Any]) -> list[Person]:
    rng = random.Random(4417)  # noqa: S311 - fixture data, not security
    people: list[Person] = []
    (bg1_upn, bg1_id), (bg2_upn, bg2_id) = main["breakglass"]
    contractor_upn, contractor_id = main["contractor"]
    old = datetime(2021, 3, 1, tzinfo=UTC)
    people += [
        Person(
            "breakglass-01",
            "Break-glass 01",
            bg1_upn,
            bg1_id,
            old,
            mail=None,
            last_sign_in=datetime(2026, 7, 14, 21, 3, tzinfo=UTC),
        ),
        Person(
            "breakglass-02",
            "Break-glass 02",
            bg2_upn,
            bg2_id,
            old,
            mail=None,
            last_sign_in=datetime(2026, 7, 14, 21, 9, tzinfo=UTC),
        ),
        Person(
            "contractor",
            "IT contractor",
            contractor_upn,
            contractor_id,
            datetime(2024, 5, 20, tzinfo=UTC),
            mail=contractor_upn,
        ),
        Person(
            "collector",
            "Evidence collector (service account)",
            main["operator"],
            oid("user:collector"),
            datetime(2026, 8, 20, tzinfo=UTC),
            mail=None,
        ),
        _member("it-lead", "Morgan", "Reyes", datetime(2019, 6, 3, tzinfo=UTC)),
        _member("owner", "Amara", "Osei", datetime(2019, 6, 3, tzinfo=UTC)),
        _member("it-support", "Riley", "Chen", datetime(2022, 1, 10, tzinfo=UTC)),
        _member(
            "former-it",
            "Pat",
            "Lindqvist",
            datetime(2020, 2, 17, tzinfo=UTC),
            disabled_from=1,
            last_sign_in=datetime(2026, 6, 20, 16, 40, tzinfo=UTC),
        ),
        _member("reception-lead", "Jordan", "Vale", datetime(2023, 4, 2, tzinfo=UTC)),
        _member("helpdesk", "Sam", "Hughes", datetime(2024, 9, 9, tzinfo=UTC)),
        _member("finance-lead", "Noor", "Haddad", datetime(2021, 11, 1, tzinfo=UTC)),
        _member("hr-lead", "Teo", "Marsh", datetime(2022, 7, 18, tzinfo=UTC)),
    ]
    # Staff: deterministic names, roles by position.
    jobs = (
        ["Clinicians"] * 16
        + ["Hygienists"] * 10
        + ["Reception"] * 10
        + ["Finance"] * 4
        + ["HR"] * 3
    )
    used: set[str] = set()
    for index, job in enumerate(jobs):
        while True:
            first, last = FIRST[(index * 7 + rng.randrange(50)) % len(FIRST)], rng.choice(LAST)
            if f"{first}.{last}" not in used:
                used.add(f"{first}.{last}")
                break
        created = datetime(2019, 6, 3, tzinfo=UTC) + timedelta(days=rng.randrange(0, 2600))
        person = _member(f"staff-{index:02d}", first, last, created)
        person.groups[job] = (1, None)
        people.append(person)
    # Leavers and joiners.
    by_key = {p.key: p for p in people}
    by_key["staff-03"].disabled_from = 1  # left before the period, still in a group
    by_key["staff-03"].last_sign_in = datetime(2026, 5, 29, 15, 2, tzinfo=UTC)
    by_key["staff-03"].groups["Imaging viewers"] = (1, None)
    by_key["staff-18"].disabled_from = 30  # hygienist leaves in October
    by_key["staff-18"].last_sign_in = datetime(2026, 9, 29, 17, 45, tzinfo=UTC)
    by_key["staff-31"].disabled_from = 80  # receptionist leaves in November
    by_key["staff-31"].last_sign_in = datetime(2026, 11, 18, 12, 11, tzinfo=UTC)
    for key, first, last, day in (
        ("joiner-1", "Ines", "Halloran", 20),
        ("joiner-2", "Theo", "Amberly", 66),
    ):
        person = _member(key, first, last, day_time(day, 9, 0), exists=(day, None))
        person.groups["Clinicians"] = (day, None)
        person.groups["Harbour Street clinic"] = (day, None)
        people.append(person)

    guests = [
        ("bs-1", "Lior", "Tamsin", PARTNER_DOMAINS[0], {}),
        ("bs-2", "Mira", "Okon", PARTNER_DOMAINS[0], {}),
        (
            "bs-3",
            "Ravi",
            "Doyle",
            PARTNER_DOMAINS[0],
            {"last_sign_in": datetime(2026, 3, 2, 10, 0, tzinfo=UTC)},
        ),
        ("bs-4", "Elin", "Sato", PARTNER_DOMAINS[0], {}),
        ("bs-5", "Femi", "Lark", PARTNER_DOMAINS[0], {}),
        ("bs-6", "Juno", "Pike", PARTNER_DOMAINS[0], {"exists": (40, None)}),
        ("acc-1", "Hal", "Wynne", PARTNER_DOMAINS[1], {}),
        ("acc-2", "Ola", "Brandt", PARTNER_DOMAINS[1], {}),
        ("acc-3", "Kit", "Morrow", PARTNER_DOMAINS[1], {}),
        ("acc-4", "Dev", "Rasmus", PARTNER_DOMAINS[1], {}),
        ("msp-1", "Ari", "Feld", PARTNER_DOMAINS[2], {}),
        ("msp-2", "Bea", "Ronan", PARTNER_DOMAINS[2], {}),
        (
            "msp-3",
            "Cal",
            "Imrie",
            PARTNER_DOMAINS[2],
            {"last_sign_in": datetime(2026, 4, 18, 8, 30, tzinfo=UTC)},
        ),
        ("msp-4", "Dee", "Strand", PARTNER_DOMAINS[2], {}),
        ("ortho-1", "Ezra", "Coyle", PARTNER_DOMAINS[3], {}),
        (
            "ortho-2",
            "Flo",
            "Quint",
            PARTNER_DOMAINS[3],
            {"last_sign_in": datetime(2026, 2, 11, 14, 20, tzinfo=UTC)},
        ),
        ("ortho-3", "Gil", "Novak", PARTNER_DOMAINS[3], {}),
        ("ortho-4", "Ida", "Brennan", PARTNER_DOMAINS[3], {}),
        ("ortho-5", "Jem", "Royce", PARTNER_DOMAINS[3], {}),
        ("old-1", "Kai", "Lomax", FORMER_PARTNER, {"never_signed_in": True}),
    ]
    guest_groups = {
        PARTNER_DOMAINS[0]: "Partner - dental lab",
        PARTNER_DOMAINS[1]: "Partner - accounting",
        PARTNER_DOMAINS[2]: "MSP support",
        PARTNER_DOMAINS[3]: "Partner - referrals",
        FORMER_PARTNER: "Partner - referrals",
    }
    for key, first, last, domain, extra in guests:
        created = datetime(2024, 1, 15, tzinfo=UTC) + timedelta(days=rng.randrange(0, 600))
        exists = extra.pop("exists", (1, None))
        if exists[0] > 1:
            created = day_time(exists[0], 11, 0)
        person = _guest(key, first, last, domain, created, exists=exists, **extra)
        person.groups[guest_groups[domain]] = (exists[0], None)
        people.append(person)
    by_key = {p.key: p for p in people}
    by_key["ortho-4"].groups["Partner - referrals"] = (1, 75)  # leaves the group
    by_key["msp-1"].groups["IT admins"] = (1, None)  # an MSP guest holds Intune admin via the group

    # Shared memberships.
    staff = [p for p in people if p.key.startswith(("staff-", "joiner-"))]
    for index, person in enumerate(staff):
        start = person.exists[0]
        person.groups.setdefault("All staff", (start, None))
        clinic = ("Harbour Street clinic", "Quayside clinic", "Northgate clinic")[index % 3]
        person.groups.setdefault(clinic, (start, None))
        if "Clinicians" in person.groups and index % 2 == 0:
            person.groups["Imaging viewers"] = (start, None)
    for key in (
        "it-lead",
        "owner",
        "it-support",
        "former-it",
        "reception-lead",
        "helpdesk",
        "finance-lead",
        "hr-lead",
        "contractor",
    ):
        by_key[key].groups["All staff"] = (1, None)
    for key in ("it-lead", "it-support", "contractor"):
        by_key[key].groups["IT admins"] = (1, None)
    by_key["former-it"].groups["IT admins"] = (1, None)
    by_key["breakglass-01"].groups["Break-glass accounts"] = (1, None)
    by_key["breakglass-02"].groups["Break-glass accounts"] = (1, None)
    for key in ("owner", "finance-lead", "hr-lead", "it-lead"):
        by_key[key].groups["Practice managers"] = (1, None)
        by_key[key].groups["Teams - Practice leadership"] = (1, None)
    for key in ("finance-lead", "owner"):
        by_key[key].groups["Payroll approvers"] = (1, None)
        by_key[key].groups["SharePoint - Finance docs"] = (1, None)
    by_key["finance-lead"].groups["Finance"] = (1, None)
    by_key["hr-lead"].groups["HR"] = (1, None)
    by_key["reception-lead"].groups["Reception"] = (1, None)
    for key in ("it-lead", "it-support"):
        by_key[key].groups["Imaging admins"] = (1, None)
        by_key[key].groups["Device enrolment"] = (1, None)
    by_key["owner"].groups["Compliance"] = (1, None)
    by_key["it-lead"].groups["Compliance"] = (1, None)
    for person in staff[:12]:
        person.groups["SharePoint - Clinical policies"] = (person.exists[0], None)
    return people


GROUPS = (
    "All staff",
    "Clinicians",
    "Hygienists",
    "Reception",
    "Practice managers",
    "IT admins",
    "Break-glass accounts",
    "Finance",
    "Imaging viewers",
    "Imaging admins",
    "Partner - dental lab",
    "Partner - accounting",
    "Partner - referrals",
    "MSP support",
    "Harbour Street clinic",
    "Quayside clinic",
    "Northgate clinic",
    "Payroll approvers",
    "HR",
    "Compliance",
    "Device enrolment",
    "SharePoint - Clinical policies",
    "SharePoint - Finance docs",
    "Teams - Practice leadership",
    "Legacy - old imaging",
)
GROUP_OWNERS = {
    "All staff": ["owner"],
    "Clinicians": ["owner"],
    "Hygienists": ["owner"],
    "Reception": ["reception-lead"],
    "Practice managers": ["owner"],
    "IT admins": ["it-lead"],
    "Finance": ["finance-lead"],
    "Imaging viewers": ["it-lead"],
    "Imaging admins": ["it-lead"],
    "Partner - dental lab": ["owner"],
    "Partner - accounting": ["finance-lead"],
    "Partner - referrals": ["owner"],
    "MSP support": ["it-lead"],
    "HR": ["hr-lead"],
    "Payroll approvers": ["finance-lead"],
    "Compliance": ["owner"],
    "Device enrolment": ["it-support"],
    "SharePoint - Clinical policies": ["owner"],
    "SharePoint - Finance docs": ["finance-lead"],
    "Teams - Practice leadership": ["owner"],
}


def group_id(name: str, main: dict[str, Any]) -> str:
    if name == "Break-glass accounts":
        return str(main["breakglass_group"])
    return oid(f"group:{name}")


def role_assignments(day: int) -> list[tuple[str, str, str]]:
    """(principal key, role name, scope) active on ``day``."""
    rows = [
        ("breakglass-01", "Global Administrator", "/"),
        ("contractor", "Global Administrator", "/"),
        ("it-lead", "Global Administrator", "/"),
        ("owner", "Global Administrator", "/"),
        ("it-support", "Global Administrator", "/"),
        ("former-it", "Global Administrator", "/"),
        ("it-lead", "Security Administrator", "/"),
        ("it-lead", "Exchange Administrator", "/"),
        ("helpdesk", "Helpdesk Administrator", "/"),
        ("it-support", "User Administrator", "/"),
        ("collector", "Global Reader", "/"),
        ("acc-1", "Global Reader", "/"),
        ("group:IT admins", "Intune Administrator", "/"),
    ]
    if day >= NEW_GLOBAL_ADMIN_DAY:
        rows.append(("reception-lead", "Global Administrator", "/"))
    return rows


APPS = (
    App(
        "pm-sync",
        "Practice management sync",
        ["it-lead"],
        {"User.Read.All": (1, None), "Group.Read.All": (1, None)},
        [],
        secret_end=datetime(2027, 3, 1, tzinfo=UTC),
    ),
    App(
        "imaging",
        "Imaging archive connector",
        ["it-support"],
        {"Sites.Read.All": (1, None)},
        [],
        certificate_end=datetime(2027, 6, 30, tzinfo=UTC),
    ),
    App(
        "payroll",
        "Payroll export (fictional)",
        ["finance-lead"],
        {"User.Read.All": (1, None)},
        [],
        secret_end=day_time(88) + timedelta(days=9),
    ),
    App(
        "backup",
        "Legacy backup agent",
        [],
        {"Directory.ReadWrite.All": (1, None), "Sites.FullControl.All": (1, None)},
        [],
        secret_end=datetime(2027, 1, 15, tzinfo=UTC),
    ),
    App(
        "mail",
        "Mail automation",
        ["it-lead"],
        {"Mail.ReadWrite": (1, None), "Mail.Send": (40, None)},
        [],
        certificate_end=datetime(2027, 9, 1, tzinfo=UTC),
    ),
    App(
        "reminders",
        "Patient reminders",
        ["reception-lead"],
        {},
        [("User.Read Calendars.ReadWrite", None)],
        secret_end=datetime(2027, 2, 20, tzinfo=UTC),
    ),
    App("referrals", "Referral portal", ["owner"], {}, [("User.Read", "owner")]),
    App(
        "scheduling",
        "Scheduling widget",
        ["it-lead"],
        {},
        [],
        secret_end=datetime(2026, 8, 1, tzinfo=UTC),
    ),
    App("expenses", "Expense reports", ["finance-lead"], {}, [("User.Read Files.Read", None)]),
    App("forms", "Website forms", ["it-support"], {}, [("User.Read", None)]),
    App(
        "onboarding",
        "HR onboarding",
        ["hr-lead"],
        {"User.Read.All": (1, None)},
        [],
        secret_end=datetime(2027, 4, 30, tzinfo=UTC),
    ),
    App(
        "signing",
        "Document signing",
        ["owner"],
        {},
        [("User.Read Files.Read", None)],
        certificate_end=datetime(2027, 1, 31, tzinfo=UTC),
    ),
)


def active(window: tuple[int, int | None], day: int) -> bool:
    start, end = window
    return start <= day and (end is None or day < end)


def tenant_state(
    day: int, main: dict[str, Any]
) -> dict[str, list[dict[str, Any]] | dict[str, Any]]:
    """Graph objects as they exist on ``day``."""
    taken = day_time(day)
    rng = random.Random(9000 + day)  # noqa: S311 - fixture data, not security
    people = [p for p in build_people(main) if p.present(day)]
    by_key = {p.key: p for p in people}

    users = []
    for person in people:
        if person.never_signed_in:
            activity = None
        elif person.last_sign_in is not None and person.last_sign_in <= taken:
            activity = person.last_sign_in
        else:
            activity = taken - timedelta(hours=rng.randrange(2, 70), minutes=rng.randrange(60))
        users.append(
            {
                "id": person.object_id,
                "displayName": person.display_name,
                "userPrincipalName": person.upn,
                "userType": "Guest" if person.guest else "Member",
                "accountEnabled": person.enabled(day),
                "createdDateTime": iso(person.created),
                "mail": person.mail,
                "signInActivity": None
                if activity is None
                else {
                    "lastSignInDateTime": iso(activity),
                    "lastNonInteractiveSignInDateTime": iso(activity - timedelta(minutes=7)),
                    "lastSuccessfulSignInDateTime": iso(activity),
                },
            }
        )

    groups = []
    members: dict[str, list[dict[str, Any]]] = {}
    owners: dict[str, list[dict[str, Any]]] = {}
    for name in GROUPS:
        gid = group_id(name, main)
        groups.append(
            {
                "id": gid,
                "displayName": name,
                "createdDateTime": "2021-03-01T09:00:00Z",
                "securityEnabled": True,
                "mailEnabled": name.startswith("Teams"),
                "groupTypes": ["Unified"] if name.startswith("Teams") else [],
                "isAssignableToRole": name in ("IT admins", "Break-glass accounts"),
            }
        )
        members[gid] = [
            {"@odata.type": "#microsoft.graph.user", "id": p.object_id}
            for p in people
            if name in p.groups and active(p.groups[name], day)
        ]
        owners[gid] = [
            {"@odata.type": "#microsoft.graph.user", "id": by_key[k].object_id}
            for k in GROUP_OWNERS.get(name, [])
            if k in by_key
        ]

    graph_sp = oid("sp:microsoft-graph")
    graph_roles = {value: oid(f"graph-role:{value}") for value in GRAPH_PERMISSIONS}
    microsoft_org = oid("org:microsoft (fictional)")
    service_principals: list[dict[str, Any]] = [
        {
            "id": graph_sp,
            "appId": MICROSOFT_GRAPH_APP_ID,
            "displayName": "Microsoft Graph",
            "accountEnabled": True,
            "servicePrincipalType": "Application",
            "appOwnerOrganizationId": microsoft_org,
            "appRoles": [
                {"id": rid, "value": value, "allowedMemberTypes": ["Application"]}
                for value, rid in graph_roles.items()
            ],
            "passwordCredentials": [],
            "keyCredentials": [],
        },
        {
            "id": oid("sp:exchange"),
            "appId": oid("appid:exchange"),
            "displayName": "Office 365 Exchange Online",
            "accountEnabled": True,
            "servicePrincipalType": "Application",
            "appOwnerOrganizationId": microsoft_org,
            "appRoles": [],
            "passwordCredentials": [],
            "keyCredentials": [],
        },
    ]
    applications = []
    app_owners: dict[str, list[dict[str, Any]]] = {}
    assignments: dict[str, list[dict[str, Any]]] = {}
    grants = []

    def credentials(app: App) -> dict[str, list[dict[str, Any]]]:
        return {
            "passwordCredentials": [
                {
                    "keyId": oid(f"secret:{app.key}"),
                    "displayName": "collector secret",
                    "endDateTime": iso(app.secret_end),
                }
            ]
            if app.secret_end
            else [],
            "keyCredentials": [
                {
                    "keyId": oid(f"cert:{app.key}"),
                    "type": "AsymmetricX509Cert",
                    "usage": "Verify",
                    "endDateTime": iso(app.certificate_end),
                }
            ]
            if app.certificate_end
            else [],
        }

    for app in APPS:
        service_principals.append(
            {
                "id": app.sp_id,
                "appId": app.app_id,
                "displayName": app.name,
                "accountEnabled": True,
                "servicePrincipalType": "Application",
                "appOwnerOrganizationId": main["tenant_id"],
                "appRoles": [],
                "passwordCredentials": [],
                "keyCredentials": [],
            }
        )
        applications.append(
            {
                "id": app.application_id,
                "appId": app.app_id,
                "displayName": app.name,
                "createdDateTime": "2023-02-14T10:00:00Z",
                **credentials(app),
            }
        )
        app_owners[app.application_id] = [
            {"@odata.type": "#microsoft.graph.user", "id": by_key[k].object_id}
            for k in app.owners
            if k in by_key
        ]
        for value, window in app.app_permissions.items():
            if not active(window, day):
                continue
            assignments.setdefault(app.sp_id, []).append(
                {
                    "id": oid(f"assignment:{app.key}:{value}").replace("-", "")[:43],
                    "appRoleId": graph_roles[value],
                    "createdDateTime": iso(
                        day_time(window[0], 10, 0)
                        if window[0] > 1
                        else datetime(2024, 3, 4, tzinfo=UTC)
                    ),
                    "principalId": app.sp_id,
                    "principalType": "ServicePrincipal",
                    "principalDisplayName": app.name,
                    "resourceId": graph_sp,
                    "resourceDisplayName": "Microsoft Graph",
                }
            )
        for scopes, user in app.delegated:
            grants.append(
                {
                    "id": oid(f"grant:{app.key}:{user}").replace("-", "")[:43],
                    "clientId": app.sp_id,
                    "consentType": "AllPrincipals" if user is None else "Principal",
                    "principalId": None if user is None else by_key[user].object_id,
                    "resourceId": graph_sp,
                    "scope": scopes,
                }
            )

    definitions = [
        {"id": template, "templateId": template, "displayName": name, "isBuiltIn": True}
        for name, template in sorted(ROLES.items())
    ]
    role_rows = []
    for key, role, scope in role_assignments(day):
        if key.startswith("group:"):
            principal = group_id(key.split(":", 1)[1], main)
        elif key in by_key:
            principal = by_key[key].object_id
        else:
            continue
        role_rows.append(
            {
                "id": oid(f"role-assignment:{key}:{role}").replace("-", "")[:43],
                "principalId": principal,
                "roleDefinitionId": ROLES[role],
                "directoryScopeId": scope,
            }
        )

    skus = [
        {
            "skuPartNumber": "SPB",
            "capabilityStatus": "Enabled",
            "servicePlans": [
                {"servicePlanName": "AAD_PREMIUM", "provisioningStatus": "Success"},
                {"servicePlanName": "INTUNE_A", "provisioningStatus": "Success"},
                {"servicePlanName": "EXCHANGE_S_STANDARD", "provisioningStatus": "Success"},
            ],
        }
    ]
    return {
        "subscribedSkus": skus,
        "users": users,
        "roleDefinitions": definitions,
        "roleAssignments": role_rows,
        "groups": groups,
        "groupMembers": members,
        "groupOwners": owners,
        "servicePrincipals": service_principals,
        "applications": applications,
        "applicationOwners": app_owners,
        "appRoleAssignments": assignments,
        "oauth2PermissionGrants": grants,
    }


# ------------------------------------------------------------- fake Graph


def fake_graph(state: dict[str, Any]) -> Callable[[httpx.Request], httpx.Response]:
    """Serve ``state`` like Graph v1.0 does for the requests the collector makes."""

    def page(items: list[dict[str, Any]], request: httpx.Request) -> httpx.Response:
        parts = urlsplit(str(request.url))
        query = parse_qs(parts.query)
        select = query.get("$select", [""])[0]
        fields = [f for f in select.split(",") if f]
        skip = int(query.get("$skiptoken", ["0"])[0])
        chunk = items[skip : skip + PAGE_SIZE]
        if fields:
            chunk = [
                {k: v for k, v in item.items() if k in fields or k == "@odata.type"}
                for item in chunk
            ]
        body: dict[str, Any] = {"value": chunk}
        if skip + PAGE_SIZE < len(items):
            rest = [(k, v) for k, v in parse_qs(parts.query).items() if k != "$skiptoken"]
            rest_query = "&".join(f"{k}={v[0]}" for k, v in rest)
            separator = "&" if rest_query else ""
            body["@odata.nextLink"] = (
                f"https://graph.microsoft.com{parts.path}?{rest_query}{separator}"
                f"$skiptoken={skip + PAGE_SIZE}"
            )
        return httpx.Response(200, json=body)

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/v1.0")
        segments = [s for s in path.split("/") if s]
        if len(segments) == 1 and segments[0] in state:
            return page(state[segments[0]], request)
        if segments[:2] == ["roleManagement", "directory"] and len(segments) == 3:
            if segments[2] == "roleEligibilitySchedules" and segments[2] not in state:
                return httpx.Response(
                    403,
                    json={"error": {"code": "AadPremiumLicenseRequired", "message": "P2 needed."}},
                )
            return page(state[segments[2]], request)
        if len(segments) == 3:
            collection, object_id, relation = segments
            table = {
                ("groups", "members"): "groupMembers",
                ("groups", "owners"): "groupOwners",
                ("applications", "owners"): "applicationOwners",
                ("servicePrincipals", "appRoleAssignments"): "appRoleAssignments",
            }.get((collection, relation))
            if table:
                return page(state[table].get(object_id, []), request)
        return httpx.Response(404, json={"error": {"code": "Request_ResourceNotFound"}})

    return handler


def record(day: int, main: dict[str, Any]) -> dict[str, Any]:
    responses: dict[str, Any] = {}
    transport = recording_transport(fake_graph(tenant_state(day, main)), responses)
    with GraphClient(lambda: "fixture-token", transport=transport, sleep=lambda _s: None) as client:
        raw = collect(client, tenant_guid=main["tenant_id"], clock=lambda: day_time(day))
    return {
        "schema": RECORDING_SCHEMA,
        "tenantId": main["tenant_id"],
        "day": day,
        "takenAt": raw["takenAt"],
        "responses": dict(sorted(responses.items())),
    }


def story(main: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema": "adjudicator.identity-story.v1",
        "tenantId": main["tenant_id"],
        "licence": "Microsoft 365 Business Premium (Entra ID P1): sign-in activity yes, PIM no",
        "partnerDomains": list(PARTNER_DOMAINS),
        "formerPartnerDomains": [FORMER_PARTNER],
        "breakGlass": [upn for upn, _ in main["breakglass"]],
        "snapshots": [
            {"day": day, "takenAt": iso(day_time(day)), "path": f"snapshot-day-{day:03d}.json"}
            for day in SNAPSHOT_DAYS
        ],
        "events": [
            {"day": 20, "description": "A clinician joins (Ines Halloran)."},
            {
                "day": 30,
                "description": "A hygienist leaves; the account is disabled, memberships stay.",
            },
            {
                "day": 40,
                "description": "A dental-lab guest is invited; Mail automation gains Mail.Send.",
            },
            {"day": 66, "description": "A clinician joins (Theo Amberly)."},
            {
                "day": NEW_GLOBAL_ADMIN_DAY,
                "description": "The reception lead (Jordan Vale) is made a Global Administrator.",
            },
            {"day": 75, "description": "An orthodontics guest leaves the referrals group."},
            {"day": 80, "description": "A receptionist leaves; the account is disabled."},
        ],
    }


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )


def generate(out: Path) -> dict[str, Any]:
    main = load_main_story()
    if out.exists():
        shutil.rmtree(out)
    result = story(main)
    for entry in result["snapshots"]:
        _write(out / entry["path"], record(entry["day"], main))
    _write(out / "story.json", result)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    result = generate(args.out)
    print(f"Wrote {len(result['snapshots'])} identity snapshots to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
