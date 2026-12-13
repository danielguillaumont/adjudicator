"""Generate a fictional 2,000-identity tenant for v4: Pemberton Logistics (fictional).

Deterministic: the same code always writes byte-identical files.

    python scripts/fixtures/generate_pemberton.py      # writes fixtures/pemberton-identity

Like ``generate_identity.py`` (whose fake Graph it reuses), it builds the tenant in
memory, serves it through a fake Graph v1.0, runs Adjudicator's real identity
collector against it and records every response. Tests and benchmarks replay the
recording through the collector.

The tenant (one snapshot, 2026-11-30; licence Microsoft 365 E5, so sign-in activity
and PIM eligibility are both available):

* about 1,850 members and 150 guests in 12 departments, some disabled, some inactive;
* about 300 groups: departments nested in "All staff", depot and project groups, four
  role-assignable groups and three payment-process groups;
* about 150 service principals and app registrations with a realistic mix of Graph
  application permissions, secrets and certificates (some expired or long-lived),
  owners and third-party (foreign) apps;
* directory roles assigned actively, through role-assignable groups and as PIM
  eligibility.

Planted on purpose, and written down in ``expected.json`` with the reason for each:
every identity that holds or can obtain a tier-0 role (and decoys that look risky but
can't), and the separation-of-duties combinations v4 M3 must find. v4 M2 and M3 are
tested against that file. Every name, domain and identifier is invented; GUIDs are
UUIDv5 values in a fixture-only namespace.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import random
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "api"))

_spec = importlib.util.spec_from_file_location(
    "generate_identity", Path(__file__).with_name("generate_identity.py")
)
assert _spec and _spec.loader
gi = importlib.util.module_from_spec(_spec)
sys.modules["generate_identity"] = gi
_spec.loader.exec_module(gi)

from adjudicator.graph_client import GraphClient  # noqa: E402
from adjudicator.graph_replay import RECORDING_SCHEMA, recording_transport  # noqa: E402
from adjudicator.identity import MICROSOFT_GRAPH_APP_ID  # noqa: E402
from adjudicator.identity_collect import collect  # noqa: E402

DEFAULT_OUT = ROOT / "fixtures" / "pemberton-identity"
NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://pemberton.example/fixtures/identity/v4")
DOMAIN = "pemberton.example"
TENANT_NAME = "Pemberton Logistics (fictional)"
TENANT_ID = str(uuid.uuid5(NAMESPACE, "tenant"))
TAKEN = datetime(2026, 11, 30, 6, 0, tzinfo=UTC)
MEMBERS = 1850
GUESTS = 150
PAGE_SIZE = 200

ROLES = {
    "Global Administrator": "62e90394-69f5-4237-9190-012177145e10",
    "Privileged Role Administrator": "e8611ab8-c189-46e8-94e1-60213ab1f814",
    "Privileged Authentication Administrator": "7be44c8a-adaf-4e2a-84d6-ab2649e08a13",
    "Application Administrator": "9b895d92-2cd3-44c7-9d02-a6ac2d5ea5c3",
    "Cloud Application Administrator": "158c047a-c907-4556-b7ef-446551a6b5f7",
    "Security Administrator": "194ae4cb-b126-40b2-bd5b-6091b380977d",
    "User Administrator": "fe930be7-5e62-47db-91af-98c3a49a38b1",
    "Helpdesk Administrator": "729827e3-9c14-49f7-bb1b-9608f156bbb8",
    "Exchange Administrator": "29232cdf-9323-42fd-ade2-1d097af3e4de",
    "Global Reader": "f2ef992c-3afb-46b9-b7cf-a126ee74c451",
}
GRAPH_PERMISSIONS = (
    "User.Read.All",
    "Group.Read.All",
    "Directory.Read.All",
    "Sites.Read.All",
    "Files.Read.All",
    "Calendars.Read",
    "Mail.Send",
    "Mail.ReadWrite",
    "Sites.FullControl.All",
    "Application.ReadWrite.All",
    "AppRoleAssignment.ReadWrite.All",
    "RoleManagement.ReadWrite.Directory",
)
DEPARTMENTS = (
    "Warehouse",
    "Drivers",
    "Fleet maintenance",
    "Customer service",
    "Sales",
    "Procurement",
    "Finance",
    "HR",
    "IT",
    "Legal",
    "Marketing",
    "Executive",
)
DEPARTMENT_WEIGHTS = (420, 380, 160, 220, 150, 80, 90, 60, 90, 30, 60, 20)
FIRST = [
    "Abel",
    "Ada",
    "Aisha",
    "Alba",
    "Alex",
    "Amir",
    "Anika",
    "Arlo",
    "Asha",
    "Aya",
    "Basil",
    "Beatriz",
    "Bram",
    "Cai",
    "Cara",
    "Cato",
    "Celia",
    "Cyrus",
    "Dalia",
    "Dane",
    "Dara",
    "Dev",
    "Dina",
    "Eamon",
    "Edie",
    "Elif",
    "Emre",
    "Enzo",
    "Esme",
    "Ezra",
    "Farah",
    "Fen",
    "Fern",
    "Finn",
    "Gael",
    "Gemma",
    "Gia",
    "Gus",
    "Hana",
    "Hedda",
    "Hugo",
    "Ida",
    "Ilsa",
    "Imani",
    "Ines",
    "Ira",
    "Iris",
    "Ivo",
    "Jada",
    "Jai",
    "Jem",
    "Jona",
    "Juno",
    "Kai",
    "Kalani",
    "Kasia",
    "Keir",
    "Kiri",
    "Lars",
    "Leni",
    "Levi",
    "Lior",
    "Lola",
    "Luca",
    "Lumi",
    "Mae",
    "Maren",
    "Mateo",
    "Mira",
    "Nadia",
    "Nell",
    "Niko",
    "Noor",
    "Odin",
    "Ola",
    "Omar",
    "Orla",
    "Otis",
    "Pax",
    "Pia",
    "Quinn",
    "Rafe",
    "Rhea",
    "Rio",
    "Rosa",
    "Rui",
    "Sami",
    "Saoirse",
    "Seb",
    "Selin",
    "Soren",
    "Suki",
    "Tali",
    "Teo",
    "Tess",
    "Theo",
    "Uma",
    "Una",
    "Valo",
    "Vera",
    "Wren",
    "Xavi",
    "Yara",
    "Yusuf",
    "Zara",
    "Zeb",
    "Zion",
]
LAST = [
    "Abara",
    "Achterberg",
    "Adeyemi",
    "Albescu",
    "Aldana",
    "Ambrose",
    "Antonelli",
    "Arkwright",
    "Ashby",
    "Bakshi",
    "Balogun",
    "Barlowe",
    "Bergstrom",
    "Blackwood",
    "Bosch",
    "Brannigan",
    "Calloway",
    "Castellan",
    "Chaudry",
    "Cordova",
    "Corrigan",
    "Dalca",
    "Danvers",
    "Delacroix",
    "Draycott",
    "Ekwueme",
    "Elsworth",
    "Esposito",
    "Farrow",
    "Fenwick",
    "Ferrante",
    "Galloway",
    "Garrick",
    "Grimaldi",
    "Halloran",
    "Hartigan",
    "Hollis",
    "Iwata",
    "Jansen",
    "Kalinowski",
    "Kavanagh",
    "Kerrigan",
    "Lacroix",
    "Lindqvist",
    "Lowther",
    "Mbeki",
    "Mercer",
    "Montague",
    "Nakamura",
    "Okonkwo",
    "Ollerton",
    "Pankhurst",
    "Petrakis",
    "Quilliam",
    "Radcliffe",
    "Ravensworth",
    "Rossetti",
    "Saltonstall",
    "Sandoval",
    "Szabo",
    "Tanaka",
    "Thackeray",
    "Underhill",
    "Vasquez",
    "Verhoeven",
    "Wakefield",
    "Whitlock",
    "Yilmaz",
    "Zabaleta",
    "Zhou",
]
PARTNERS = (
    "harbor-freight-audit.example",
    "northgate-consulting.example",
    "swiftlane-couriers.example",
    "ledgerwise-accounting.example",
    "bluecrate-it.example",
)


def oid(name: str) -> str:
    return str(uuid.uuid5(NAMESPACE, name))


def iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


class Tenant:
    """The whole fictional tenant and the planted findings."""

    def __init__(self) -> None:
        self.rng = random.Random(4242)  # noqa: S311 - fixture data, not security
        self.users: list[dict[str, Any]] = []
        self.by_name: dict[str, dict[str, Any]] = {}
        self.dept_members: dict[str, list[str]] = {d: [] for d in DEPARTMENTS}
        self.groups: list[dict[str, Any]] = []
        self.group_members: dict[str, list[dict[str, Any]]] = {}
        self.group_owners: dict[str, list[dict[str, Any]]] = {}
        self.group_by_name: dict[str, str] = {}
        self.role_assignments: list[dict[str, Any]] = []
        self.eligibility: list[dict[str, Any]] = []
        self.service_principals: list[dict[str, Any]] = []
        self.applications: list[dict[str, Any]] = []
        self.app_owners: dict[str, list[dict[str, Any]]] = {}
        self.app_assignments: dict[str, list[dict[str, Any]]] = {}
        self.grants: list[dict[str, Any]] = []
        self.graph_sp = oid("sp:microsoft-graph")
        self.graph_roles = {value: oid(f"graph-role:{value}") for value in GRAPH_PERMISSIONS}
        self.expected: dict[str, Any] = {"tier0": [], "notTier0": [], "sod": []}

    # -------------------------------------------------------------- people

    def _person(
        self,
        key: str,
        display: str,
        *,
        guest: bool = False,
        dept: str | None = None,
        partner: str | None = None,
        enabled: bool = True,
        last_days: int | None = 1,
    ) -> dict[str, Any]:
        local = display.lower().replace(" ", ".").replace("'", "")
        n, upn_local = 2, local
        taken_names = {u["_local"] for u in self.users}
        while upn_local in taken_names:
            upn_local, n = f"{local}{n}", n + 1
        if guest:
            assert partner
            mail = f"{upn_local}@{partner}"
            upn = f"{upn_local}_{partner}#EXT#@{DOMAIN}"
        else:
            mail = upn = f"{upn_local}@{DOMAIN}"
        created = datetime(2019, 1, 7, tzinfo=UTC) + timedelta(days=self.rng.randrange(0, 2400))
        activity = None
        if last_days is not None:
            moment = TAKEN - timedelta(days=last_days, hours=self.rng.randrange(0, 20))
            activity = {
                "lastSignInDateTime": iso(moment),
                "lastNonInteractiveSignInDateTime": iso(moment - timedelta(minutes=9)),
                "lastSuccessfulSignInDateTime": iso(moment),
            }
        user = {
            "_key": key,
            "_local": upn_local,
            "_dept": dept,
            "id": oid(f"user:{key}"),
            "displayName": display,
            "userPrincipalName": upn,
            "userType": "Guest" if guest else "Member",
            "accountEnabled": enabled,
            "createdDateTime": iso(min(created, TAKEN - timedelta(days=30))),
            "mail": mail,
            "signInActivity": activity,
        }
        self.users.append(user)
        self.by_name[display] = user
        if dept:
            self.dept_members[dept].append(user["id"])
        return user

    def build_people(self) -> None:
        names = [f"{f} {last}" for last in LAST for f in FIRST]
        self.rng.shuffle(names)
        planted = (
            # (display, department) for the people the planted findings refer to.
            ("Noor Halloran", "IT"),
            ("Teo Ravensworth", "IT"),
            ("Ines Wakefield", "IT"),
            ("Orla Draycott", "IT"),
            ("Kasia Montague", "IT"),
            ("Rafe Kavanagh", "Finance"),
            ("Lumi Szabo", "IT"),
            ("Dane Ollerton", "Executive"),
            ("Mira Castellan", "Finance"),
            ("Jada Lindqvist", "Legal"),
            ("Hugo Bergstrom", "IT"),
            ("Selin Corrigan", "IT"),
        )
        reserved = {name for name, _ in planted}
        for name, dept in planted:
            self._person(f"planted:{name}", name, dept=dept)
        pool = [n for n in names if n not in reserved]
        counts = list(DEPARTMENT_WEIGHTS)
        index = 0
        for dept, count in zip(DEPARTMENTS, counts, strict=True):
            for _ in range(count - sum(1 for _n, d in planted if d == dept)):
                name = pool[index]
                index += 1
                roll = self.rng.random()
                self._person(
                    f"member:{index}",
                    name,
                    dept=dept,
                    enabled=roll > 0.03,
                    last_days=None
                    if roll < 0.01
                    else (
                        self.rng.randrange(95, 400) if roll < 0.08 else self.rng.randrange(0, 20)
                    ),
                )
        while sum(1 for u in self.users if u["userType"] == "Member") < MEMBERS:
            name = pool[index]
            index += 1
            self._person(f"member:{index}", name, dept="Warehouse")
        # Break-glass accounts: emergency access, never used.
        self._person("breakglass:1", "Emergency Access 01", dept="IT", last_days=None)
        self._person("breakglass:2", "Emergency Access 02", dept="IT", last_days=None)
        # Guests from partners; one consultant is planted below.
        self._person(
            "guest:consultant", "Cyrus Petrakis", guest=True, partner=PARTNERS[1], last_days=3
        )
        while sum(1 for u in self.users if u["userType"] == "Guest") < GUESTS:
            name = pool[index]
            index += 1
            roll = self.rng.random()
            self._person(
                f"guest:{index}",
                name,
                guest=True,
                partner=PARTNERS[index % len(PARTNERS)],
                last_days=None
                if roll < 0.1
                else (self.rng.randrange(120, 500) if roll < 0.35 else self.rng.randrange(0, 60)),
            )

    def uid(self, display: str) -> str:
        return str(self.by_name[display]["id"])

    # -------------------------------------------------------------- groups

    def _group(
        self,
        name: str,
        *,
        role_assignable: bool = False,
        unified: bool = False,
        members: list[str] | None = None,
        groups: list[str] | None = None,
        owners: list[str] | None = None,
    ) -> str:
        gid = oid(f"group:{name}")
        self.group_by_name[name] = gid
        self.groups.append(
            {
                "id": gid,
                "displayName": name,
                "createdDateTime": "2021-06-01T09:00:00Z",
                "securityEnabled": True,
                "mailEnabled": unified,
                "groupTypes": ["Unified"] if unified else [],
                "isAssignableToRole": role_assignable,
            }
        )
        self.group_members[gid] = [
            {"@odata.type": "#microsoft.graph.user", "id": m} for m in (members or [])
        ] + [{"@odata.type": "#microsoft.graph.group", "id": g} for g in (groups or [])]
        self.group_owners[gid] = [
            {"@odata.type": "#microsoft.graph.user", "id": o} for o in (owners or [])
        ]
        return gid

    def build_groups(self) -> None:
        dept_groups = []
        for dept in DEPARTMENTS:
            owner = self.dept_members[dept][0]
            dept_groups.append(
                self._group(f"Dept - {dept}", members=self.dept_members[dept], owners=[owner])
            )
        # Nesting: "All staff" holds every department group. Not privileged.
        self._group(
            "All staff", unified=True, groups=dept_groups, owners=[self.uid("Dane Ollerton")]
        )
        member_ids = [u["id"] for u in self.users if u["userType"] == "Member"]
        guest_ids = [u["id"] for u in self.users if u["userType"] == "Guest"]
        for depot in range(1, 41):
            members = self.rng.sample(member_ids, self.rng.randrange(8, 45))
            self._group(f"Depot {depot:02d} staff", members=members, owners=[members[0]])
        for project in range(1, 231):
            members = self.rng.sample(member_ids, self.rng.randrange(3, 25))
            if project % 7 == 0:
                members += self.rng.sample(guest_ids, self.rng.randrange(1, 4))
            owners = [] if project % 23 == 0 else [members[0]]
            self._group(
                f"Project {project:03d}", unified=project % 3 == 0, members=members, owners=owners
            )
        # Role-assignable groups (which can't contain other groups).
        self._group(
            "Tier-0 admins",
            role_assignable=True,
            members=[self.uid("Teo Ravensworth"), self.uid("Ines Wakefield")],
            owners=[self.uid("Noor Halloran")],
        )
        self._group(
            "Break-glass accounts",
            role_assignable=True,
            members=[self.uid("Emergency Access 01"), self.uid("Emergency Access 02")],
            owners=[],
        )
        self._group(
            "Identity admins",
            role_assignable=True,
            members=[self.uid("Hugo Bergstrom")],
            owners=[self.uid("Hugo Bergstrom")],
        )
        helpdesk = self.rng.sample(self.dept_members["IT"][5:], 8)
        self._group(
            "Helpdesk operators",
            role_assignable=True,
            members=helpdesk,
            owners=[self.uid("Hugo Bergstrom")],
        )
        # Business separation of duties: who may submit and who may approve payments.
        finance = self.dept_members["Finance"]
        self._group(
            "Payments - submit",
            members=[*finance[2:12], self.uid("Mira Castellan")],
            owners=[finance[0]],
        )
        self._group(
            "Payments - approve",
            members=[*finance[12:16], self.uid("Mira Castellan")],
            owners=[finance[0]],
        )
        self._group(
            "Vendor master - edit",
            members=[*finance[16:20], self.uid("Rafe Kavanagh")],
            owners=[finance[0]],
        )
        # A group owned by an ordinary user that only *looks* privileged: not role-assignable.
        self._group(
            "IT admin tools (not role-assignable)",
            members=self.dept_members["IT"][10:20],
            owners=[self.uid("Jada Lindqvist")],
        )

    # -------------------------------------------------------------- roles

    def _assign(self, principal: str, role: str, *, eligible: bool = False, key: str = "") -> None:
        row_id = oid(f"role:{principal}:{role}:{eligible}{key}").replace("-", "")[:43]
        if eligible:
            self.eligibility.append(
                {
                    "id": row_id,
                    "principalId": principal,
                    "roleDefinitionId": ROLES[role],
                    "directoryScopeId": "/",
                    "memberType": "Direct",
                    "status": "Provisioned",
                    "scheduleInfo": {
                        "startDateTime": "2026-06-01T00:00:00Z",
                        "expiration": {
                            "type": "afterDateTime",
                            "endDateTime": "2027-05-31T00:00:00Z",
                        },
                    },
                }
            )
        else:
            self.role_assignments.append(
                {
                    "id": row_id,
                    "principalId": principal,
                    "roleDefinitionId": ROLES[role],
                    "directoryScopeId": "/",
                }
            )

    def build_roles(self) -> None:
        g = self.group_by_name
        self._assign(g["Tier-0 admins"], "Global Administrator")
        self._assign(g["Break-glass accounts"], "Global Administrator")
        self._assign(g["Identity admins"], "User Administrator")
        self._assign(g["Helpdesk operators"], "Helpdesk Administrator")
        self._assign(self.uid("Cyrus Petrakis"), "Privileged Authentication Administrator")
        self._assign(self.uid("Kasia Montague"), "Application Administrator")
        self._assign(self.uid("Lumi Szabo"), "Cloud Application Administrator")
        self._assign(self.uid("Lumi Szabo"), "Privileged Role Administrator")
        self._assign(self.uid("Selin Corrigan"), "Security Administrator")
        self._assign(self.uid("Selin Corrigan"), "Global Reader")
        self._assign(self.uid("Jada Lindqvist"), "Global Reader")
        self._assign(self.uid("Dane Ollerton"), "Exchange Administrator")
        self._assign(self.uid("Orla Draycott"), "Global Administrator", eligible=True)
        for display in self.rng.sample(
            [
                self.by_name[n]["displayName"]
                for n in self.by_name
                if self.by_name[n]["_dept"] == "IT"
                and n
                not in {
                    "Noor Halloran",
                    "Teo Ravensworth",
                    "Ines Wakefield",
                    "Orla Draycott",
                    "Kasia Montague",
                    "Lumi Szabo",
                    "Hugo Bergstrom",
                    "Selin Corrigan",
                }
            ],
            5,
        ):
            self._assign(self.uid(display), "Security Administrator", eligible=True)

    # -------------------------------------------------------------- apps

    def _app(
        self,
        key: str,
        name: str,
        *,
        permissions: tuple[str, ...] = (),
        owners: list[str] | None = None,
        foreign: bool = False,
        secret_days: int | None = None,
        cert_days: int | None = None,
        secret_age_days: int = 200,
        delegated: str | None = None,
    ) -> str:
        sp_id, app_id, application_id = oid(f"sp:{key}"), oid(f"appid:{key}"), oid(f"app:{key}")
        owner_org = oid(f"org:{key}") if foreign else TENANT_ID
        self.service_principals.append(
            {
                "id": sp_id,
                "appId": app_id,
                "displayName": name,
                "accountEnabled": True,
                "servicePrincipalType": "Application",
                "appOwnerOrganizationId": owner_org,
                "appRoles": [],
                "passwordCredentials": [],
                "keyCredentials": [],
            }
        )
        if not foreign:
            start = TAKEN - timedelta(days=secret_age_days)
            self.applications.append(
                {
                    "id": application_id,
                    "appId": app_id,
                    "displayName": name,
                    "createdDateTime": iso(start - timedelta(days=30)),
                    "passwordCredentials": [
                        {
                            "keyId": oid(f"secret:{key}"),
                            "displayName": "client secret",
                            "startDateTime": iso(start),
                            "endDateTime": iso(TAKEN + timedelta(days=secret_days)),
                        }
                    ]
                    if secret_days is not None
                    else [],
                    "keyCredentials": [
                        {
                            "keyId": oid(f"cert:{key}"),
                            "type": "AsymmetricX509Cert",
                            "usage": "Verify",
                            "startDateTime": iso(start),
                            "endDateTime": iso(TAKEN + timedelta(days=cert_days)),
                        }
                    ]
                    if cert_days is not None
                    else [],
                }
            )
            self.app_owners[application_id] = [
                {"@odata.type": "#microsoft.graph.user", "id": o} for o in (owners or [])
            ]
        for value in permissions:
            self.app_assignments.setdefault(sp_id, []).append(
                {
                    "id": oid(f"assign:{key}:{value}").replace("-", "")[:43],
                    "appRoleId": self.graph_roles[value],
                    "createdDateTime": "2025-03-04T10:00:00Z",
                    "principalId": sp_id,
                    "principalType": "ServicePrincipal",
                    "principalDisplayName": name,
                    "resourceId": self.graph_sp,
                    "resourceDisplayName": "Microsoft Graph",
                }
            )
        if delegated:
            self.grants.append(
                {
                    "id": oid(f"grant:{key}").replace("-", "")[:43],
                    "clientId": sp_id,
                    "consentType": "AllPrincipals",
                    "principalId": None,
                    "resourceId": self.graph_sp,
                    "scope": delegated,
                }
            )
        return sp_id

    def build_apps(self) -> None:
        self.service_principals.append(
            {
                "id": self.graph_sp,
                "appId": MICROSOFT_GRAPH_APP_ID,
                "displayName": "Microsoft Graph",
                "accountEnabled": True,
                "servicePrincipalType": "Application",
                "appOwnerOrganizationId": oid("org:microsoft (fictional)"),
                "appRoles": [
                    {"id": rid, "value": value, "allowedMemberTypes": ["Application"]}
                    for value, rid in self.graph_roles.items()
                ],
                "passwordCredentials": [],
                "keyCredentials": [],
            }
        )
        it = self.dept_members["IT"]
        # Planted: apps whose permissions are as good as tier 0.
        self._app(
            "dirsync",
            "Directory Sync Helper",
            permissions=("RoleManagement.ReadWrite.Directory", "User.Read.All"),
            owners=[self.uid("Rafe Kavanagh")],
            secret_days=400,
            secret_age_days=900,
        )
        self._app(
            "automation",
            "Automation Runner",
            permissions=("AppRoleAssignment.ReadWrite.All",),
            owners=[],
            cert_days=200,
        )
        self._app(
            "hrconnector",
            "Legacy HR Connector",
            permissions=("Application.ReadWrite.All", "User.Read.All"),
            owners=[self.uid("Mira Castellan")],
            secret_days=-40,
            secret_age_days=760,
        )
        # Decoys: high impact, but not a route to tier 0.
        self._app(
            "mailarchiver",
            "Mail Archiver (third-party)",
            permissions=("Mail.ReadWrite",),
            foreign=True,
        )
        self._app(
            "intranet",
            "Intranet Search",
            permissions=("Sites.FullControl.All", "Files.Read.All"),
            owners=[it[3]],
            cert_days=300,
        )
        catalogue = (
            ("Route planner", ("User.Read.All", "Calendars.Read")),
            ("Fleet telematics", ("Directory.Read.All",)),
            ("Payroll export", ("User.Read.All",)),
            ("Customer portal", ()),
            ("Expense scanner", ("Files.Read.All",)),
            ("Signage", ()),
            ("Notifications", ("Mail.Send",)),
            ("Reporting", ("Group.Read.All", "Sites.Read.All")),
        )
        for index in range(1, 146):
            name, permissions = catalogue[index % len(catalogue)]
            foreign = index % 5 == 0
            roll = self.rng.random()
            self._app(
                f"app:{index}",
                f"{name} {index:03d}" + (" (third-party)" if foreign else ""),
                permissions=permissions,
                owners=[] if index % 9 == 0 else [self.rng.choice(it)],
                foreign=foreign,
                secret_days=None
                if roll < 0.35
                else (-self.rng.randrange(1, 300) if roll < 0.45 else self.rng.randrange(30, 900)),
                cert_days=self.rng.randrange(60, 700) if roll < 0.5 else None,
                secret_age_days=self.rng.randrange(30, 1100),
                delegated="User.Read" if index % 4 == 0 else None,
            )

    # ------------------------------------------------------------ review labels

    def review_labels(self) -> dict[str, Any]:
        """What a careful reviewer should act on, from the story (v4 M4).

        Written from what was planted, not from Adjudicator's rules, so the risk
        ranking can be measured against it. "Act" means change it or scrutinise it:
        every grant of a disabled or idle (90+ days, known) account, and the grants
        that make up a planted tier-0 route or separation-of-duties conflict.
        Everything else in a full review is labelled fine, including the decoys and
        the break-glass accounts.
        """
        principals = []
        for user in sorted(self.users, key=lambda u: u["id"]):
            activity = user.get("signInActivity")
            last = (
                datetime.fromisoformat(activity["lastSignInDateTime"].replace("Z", "+00:00"))
                if activity
                else None
            )
            if not user["accountEnabled"]:
                principals.append(
                    {"objectId": user["id"], "name": user["displayName"], "why": "disabled"}
                )
            elif last is not None and (TAKEN - last).days >= 90:
                principals.append(
                    {"objectId": user["id"], "name": user["displayName"], "why": "idle 90+ days"}
                )
        sp_ids = {sp["displayName"]: sp["id"] for sp in self.service_principals}
        group_ids = self.group_by_name

        def person(name: str) -> str:
            return self.uid(name)

        route = "planted tier-0 route"
        conflict = "planted separation-of-duties conflict"
        grants = [
            (group_ids["Tier-0 admins"], "Tier-0 admins", "Global Administrator", route),
            (person("Teo Ravensworth"), "Teo Ravensworth", "Tier-0 admins", route),
            (person("Ines Wakefield"), "Ines Wakefield", "Tier-0 admins", route),
            (person("Noor Halloran"), "Noor Halloran", "Tier-0 admins", route),
            (person("Orla Draycott"), "Orla Draycott", "Global Administrator", route),
            (
                person("Cyrus Petrakis"),
                "Cyrus Petrakis",
                "Privileged Authentication Administrator",
                route,
            ),
            (person("Lumi Szabo"), "Lumi Szabo", "Privileged Role Administrator", route),
            (person("Lumi Szabo"), "Lumi Szabo", "Cloud Application Administrator", conflict),
            (person("Kasia Montague"), "Kasia Montague", "Application Administrator", route),
            (
                sp_ids["Directory Sync Helper"],
                "Directory Sync Helper",
                "Microsoft Graph: RoleManagement.ReadWrite.Directory",
                route,
            ),
            (
                sp_ids["Automation Runner"],
                "Automation Runner",
                "Microsoft Graph: AppRoleAssignment.ReadWrite.All",
                route,
            ),
            (
                sp_ids["Legacy HR Connector"],
                "Legacy HR Connector",
                "Microsoft Graph: Application.ReadWrite.All",
                route,
            ),
            (person("Mira Castellan"), "Mira Castellan", "Payments - submit", conflict),
            (person("Mira Castellan"), "Mira Castellan", "Payments - approve", conflict),
        ]
        return {
            "about": (
                "Fictional review labels for Pemberton Logistics. act = a careful reviewer "
                "should change or scrutinise the grant; everything else is fine."
            ),
            "actOnEveryGrantOf": principals,
            "actOnGrant": [
                {"objectId": o, "name": n, "resource": r, "why": w} for o, n, r, w in grants
            ],
        }

    # -------------------------------------------------------------- expected

    def write_expected(self) -> None:
        t0 = self.expected["tier0"]

        def add(name: str, kind: str, reason: str, planted: str) -> None:
            t0.append({"principal": name, "kind": kind, "reason": reason, "planted": planted})

        add("Tier-0 admins", "group", "Holds Global Administrator (active).", "T1")
        add(
            "Teo Ravensworth",
            "member",
            "Member of Tier-0 admins, which holds Global Administrator.",
            "T1",
        )
        add(
            "Ines Wakefield",
            "member",
            "Member of Tier-0 admins, which holds Global Administrator.",
            "T1",
        )
        add(
            "Noor Halloran",
            "member",
            (
                "Owns Tier-0 admins (role-assignable): can add themself, and so become Global "
                "Administrator."
            ),
            "T2",
        )
        add("Break-glass accounts", "group", "Holds Global Administrator (active).", "T3")
        add(
            "Emergency Access 01",
            "member",
            "Member of Break-glass accounts (Global Administrator).",
            "T3",
        )
        add(
            "Emergency Access 02",
            "member",
            "Member of Break-glass accounts (Global Administrator).",
            "T3",
        )
        add("Orla Draycott", "member", "Eligible (PIM) for Global Administrator.", "T4")
        add(
            "Cyrus Petrakis",
            "guest",
            (
                "Active Privileged Authentication Administrator: can reset any Global "
                "Administrator's credentials."
            ),
            "T5",
        )
        add(
            "Lumi Szabo",
            "member",
            (
                "Active Privileged Role Administrator: can assign any role, including Global "
                "Administrator."
            ),
            "T6",
        )
        add(
            "Directory Sync Helper",
            "service_principal",
            "Application permission RoleManagement.ReadWrite.Directory: can assign any role.",
            "T7",
        )
        add(
            "Rafe Kavanagh",
            "member",
            "Owns Directory Sync Helper's app registration: can add a credential and act as it.",
            "T7",
        )
        add(
            "Automation Runner",
            "service_principal",
            (
                "Application permission AppRoleAssignment.ReadWrite.All: can grant itself "
                "RoleManagement.ReadWrite.Directory."
            ),
            "T8",
        )
        add(
            "Legacy HR Connector",
            "service_principal",
            (
                "Application permission Application.ReadWrite.All: can add credentials to "
                "Directory Sync Helper and act as it."
            ),
            "T9",
        )
        add(
            "Mira Castellan",
            "member",
            "Owns Legacy HR Connector's app registration: can act as it.",
            "T9",
        )
        add(
            "Kasia Montague",
            "member",
            (
                "Active Application Administrator: can add credentials to any app, including "
                "tier-0 ones."
            ),
            "T10",
        )
        nt = self.expected["notTier0"]
        for name, reason in (
            (
                "Hugo Bergstrom",
                (
                    "User Administrator (through Identity admins) and owner of role-assignable "
                    "groups that don't hold tier-0 roles."
                ),
            ),
            (
                "Identity admins",
                "Holds User Administrator: can't reset administrators' credentials.",
            ),
            ("Helpdesk operators", "Holds Helpdesk Administrator only."),
            (
                "Selin Corrigan",
                (
                    "Security Administrator and Global Reader: powerful, but not a route to Global "
                    "Administrator."
                ),
            ),
            ("Jada Lindqvist", "Global Reader and owner of a group that isn't role-assignable."),
            (
                "Dane Ollerton",
                (
                    "Exchange Administrator; owns All staff, which nests department groups "
                    "but holds no role."
                ),
            ),
            (
                "Mail Archiver (third-party)",
                "Mail.ReadWrite is high impact but grants no directory roles.",
            ),
            (
                "Intranet Search",
                "Sites.FullControl.All is high impact but grants no directory roles.",
            ),
            ("All staff", "Nests the department groups; holds no role."),
        ):
            nt.append({"principal": name, "reason": reason})
        self.expected["sod"] = [
            {
                "rule": "consent-and-role-assignment",
                "principal": "Lumi Szabo",
                "holds": ["Cloud Application Administrator", "Privileged Role Administrator"],
                "planted": "S1",
            },
            {
                "rule": "payments-submit-and-approve",
                "principal": "Mira Castellan",
                "holds": ["Payments - submit", "Payments - approve"],
                "planted": "S2",
            },
            {
                "rule": "vendor-edit-and-payments",
                "principal": "Rafe Kavanagh",
                "holds": ["Vendor master - edit"],
                "planted": "S3 (decoy: one side only, must not match)",
            },
            {
                "rule": "security-admin-and-global-reader",
                "principal": "Selin Corrigan",
                "holds": ["Security Administrator", "Global Reader"],
                "planted": "S4 (decoy: allowed combination, must not match)",
            },
        ]

    # -------------------------------------------------------------- Graph state

    def state(self) -> dict[str, Any]:
        def public(row: dict[str, Any]) -> dict[str, Any]:
            return {k: v for k, v in row.items() if not k.startswith("_")}

        definitions = [
            {"id": template, "templateId": template, "displayName": name, "isBuiltIn": True}
            for name, template in sorted(ROLES.items())
        ]
        skus = [
            {
                "skuPartNumber": "SPE_E5",
                "capabilityStatus": "Enabled",
                "servicePlans": [
                    {"servicePlanName": "AAD_PREMIUM", "provisioningStatus": "Success"},
                    {"servicePlanName": "AAD_PREMIUM_P2", "provisioningStatus": "Success"},
                    {"servicePlanName": "EXCHANGE_S_ENTERPRISE", "provisioningStatus": "Success"},
                ],
            }
        ]
        return {
            "subscribedSkus": skus,
            "users": [public(u) for u in self.users],
            "roleDefinitions": definitions,
            "roleAssignments": self.role_assignments,
            "roleEligibilitySchedules": self.eligibility,
            "groups": self.groups,
            "groupMembers": self.group_members,
            "groupOwners": self.group_owners,
            "servicePrincipals": self.service_principals,
            "applications": self.applications,
            "applicationOwners": self.app_owners,
            "appRoleAssignments": self.app_assignments,
            "oauth2PermissionGrants": self.grants,
        }


def build() -> Tenant:
    tenant = Tenant()
    tenant.build_people()
    tenant.build_groups()
    tenant.build_roles()
    tenant.build_apps()
    tenant.write_expected()
    return tenant


def record(tenant: Tenant) -> dict[str, Any]:
    gi.PAGE_SIZE = PAGE_SIZE
    responses: dict[str, Any] = {}
    transport = recording_transport(gi.fake_graph(tenant.state()), responses)
    with GraphClient(lambda: "fixture-token", transport=transport, sleep=lambda _s: None) as client:
        raw = collect(client, tenant_guid=TENANT_ID, clock=lambda: TAKEN)
    return {
        "schema": RECORDING_SCHEMA,
        "tenantId": TENANT_ID,
        "day": 1,
        "takenAt": raw["takenAt"],
        "responses": dict(sorted(responses.items())),
    }


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
        newline="\n",
    )


GENERATED = ("snapshot.json", "story.json", "expected.json", "review-labels.json")


def generate(out: Path) -> dict[str, Any]:
    tenant = build()
    # Replace only the generated files: README.md is written by hand.
    for name in GENERATED:
        (out / name).unlink(missing_ok=True)
    story = {
        "tenant": {"displayName": TENANT_NAME, "primaryDomain": DOMAIN, "tenantGuid": TENANT_ID},
        "snapshots": [{"path": "snapshot.json", "takenAt": iso(TAKEN)}],
        "counts": {
            "members": sum(1 for u in tenant.users if u["userType"] == "Member"),
            "guests": sum(1 for u in tenant.users if u["userType"] == "Guest"),
            "groups": len(tenant.groups),
            "servicePrincipals": len(tenant.service_principals),
            "applications": len(tenant.applications),
            "activeRoleAssignments": len(tenant.role_assignments),
            "eligibleRoleAssignments": len(tenant.eligibility),
        },
    }
    _write(out / "snapshot.json", record(tenant))
    _write(out / "story.json", story)
    (out / "review-labels.json").write_text(
        json.dumps(tenant.review_labels(), indent=1, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (out / "expected.json").write_text(
        json.dumps(tenant.expected, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    return story


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    story = generate(args.out)
    print(f"Wrote {TENANT_NAME} to {args.out}: {json.dumps(story['counts'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
