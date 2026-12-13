"""Access review campaigns: the demo review, staleness, evidence, API, sheets and redaction."""

from __future__ import annotations

import io
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session
from test_identity import raw_snapshot

from adjudicator import demo
from adjudicator.campaigns import coverage, effective_status
from adjudicator.catalogs import load_bundle
from adjudicator.config import get_settings
from adjudicator.dockets import get_framework
from adjudicator.frameworks import sync_catalogs
from adjudicator.identity import raw_values
from adjudicator.models import LedgerEntry, ReviewCampaign, Tenant
from adjudicator.review_sheets import COLUMNS, SheetRow, read_sheet, write_csv, write_xlsx
from adjudicator.writ import export_writ, parse_period

BUNDLE = load_bundle(get_settings().catalog_dir)
FUTURE = (datetime.now(UTC) + timedelta(days=14)).isoformat()


@pytest.fixture
def story(engine: Engine, data_dir: Path) -> Session:
    session = Session(engine)
    sync_catalogs(session, BUNDLE, data_dir=data_dir)
    assert demo.seed_identity(session, data_dir) == 3
    return session


@pytest.fixture
def reviewed(story: Session, data_dir: Path) -> Session:
    assert demo.seed_access_review(story, data_dir) == 1
    return story


def _tenant(session: Session) -> Tenant:
    return session.scalars(select(Tenant).where(Tenant.is_demo.is_(True))).one()


def _entries(session: Session, entry_type: str) -> list[LedgerEntry]:
    return list(
        session.scalars(
            select(LedgerEntry)
            .where(LedgerEntry.entry_type == entry_type)
            .order_by(LedgerEntry.seq)
        )
    )


def _ledger_size(session: Session) -> int:
    return int(session.scalar(select(func.count()).select_from(LedgerEntry)) or 0)


# ------------------------------------------------------------- demo review


def test_the_demo_review_is_complete_and_fully_ledgered(reviewed: Session) -> None:
    campaign = reviewed.scalars(select(ReviewCampaign)).one()
    assert campaign.status == "completed" and campaign.name == "Autumn access review"
    items = list(campaign.items)
    assert len(items) == 62
    assert Counter(i.item_group for i in items) == {
        "guests": 21,
        "app_permissions": 17,
        "privileged_roles": 12,
        "groups": 12,
    }
    assert Counter(i.decision for i in items) == {"keep": 54, "revoke": 8}
    decided = _entries(reviewed, "review.decided")
    assert len(decided) == 62  # one ledger entry per item, however it was decided
    via = Counter(e.payload["via"] for e in decided)
    assert via == {"sheet": 21, "app": 41}
    assert all(
        e.actor == "Practice manager (offline sheet)"
        for e in decided
        if e.payload["via"] == "sheet"
    )
    for entry_type in (
        "campaign.created",
        "campaign.sheet_exported",
        "campaign.sheet_imported",
        "campaign.completed",
    ):
        assert len(_entries(reviewed, entry_type)) == 1, entry_type
    evidence = [e for e in _entries(reviewed, "document.added") if e.payload.get("campaignId")]
    assert sorted((e.payload["framework"], e.payload["controlRef"]) for e in evidence) == [
        ("iso-27001-2022", "5.15"),
        ("iso-27001-2022", "5.18"),
        ("nist-csf-2", "PR.AA-05"),
        ("soc2-tsc-2017", "CC6.2"),
        ("soc2-tsc-2017", "CC6.3"),
    ]
    revoked = sorted({i.resource_name for i in items if i.decision == "revoke"})
    assert revoked == [
        "Global Administrator",
        "MSP support",
        "Microsoft Graph: Directory.ReadWrite.All",
        "Microsoft Graph: Sites.FullControl.All",
        "Partner - dental lab",
        "Partner - referrals",
    ]
    assert all(i.justification for i in items if i.decision == "revoke" or i.privileged)


def test_the_day_70_global_admin_is_unreviewed_and_the_leaver_is_stale(reviewed: Session) -> None:
    cov = coverage(reviewed, _tenant(reviewed))
    assert cov["summary"] == "1 privileged grant unreviewed since the 20 Oct 2026 review."
    assert cov["counts"]["privilegedUnreviewed"] == 1
    assert cov["counts"]["stale"] == 1
    # What appeared after the review comes first, then what changed since.
    assert cov["grants"][0]["reason"].startswith("Appeared after")
    assert cov["grants"][1]["status"] == "stale"
    unreviewed = [g for g in cov["grants"] if g["reason"].startswith("Appeared after")]
    assert len(unreviewed) == 1
    assert unreviewed[0]["resource"]["name"] == "Global Administrator"
    stale = [g for g in cov["grants"] if g["status"] == "stale"]
    assert [g["resource"]["name"] for g in stale] == ["Reception"]
    assert (
        stale[0]["reason"]
        == "Changed since it was reviewed on 16 Oct 2026 (the account is now disabled)."
    )


def test_items_show_their_status_in_the_latest_snapshot(
    client: TestClient, reviewed: Session
) -> None:
    campaign = reviewed.scalars(select(ReviewCampaign)).one()
    detail = client.get(f"/api/access/campaigns/{campaign.id}").json()
    statuses = Counter(i["reviewStatus"] for i in detail["itemList"])
    # One guest left the referrals group on day 75; the receptionist was disabled on day 80.
    assert statuses == {"current": 60, "stale": 1, "removed": 1}
    assert detail["status"] == "completed"
    assert [e["controlRef"] for e in detail["evidence"]] == [
        "5.15",
        "5.18",
        "PR.AA-05",
        "CC6.2",
        "CC6.3",
    ]


def test_a_completed_review_is_evidence_in_dockets_and_writs(
    client: TestClient, reviewed: Session, data_dir: Path
) -> None:
    docket = client.get("/api/dockets/nist-csf-2/controls/PR.AA-05").json()
    evidence = [m for m in docket["manualEvidence"] if m["kind"] == "access_review"]
    assert [m["title"] for m in evidence] == [
        "Access review “Autumn access review”, completed 20 Oct 2026"
    ]
    soc2 = client.get("/api/dockets/soc2-tsc-2017/controls/CC6.2").json()
    assert soc2["status"]["status"] == "partial"  # only manual evidence: nothing was tested
    exported = export_writ(
        reviewed,
        data_dir=data_dir,
        tenant=_tenant(reviewed),
        framework=get_framework(reviewed, "nist-csf-2"),
        period=parse_period("2026-09-01", "2026-11-29", today=datetime(2026, 11, 30).date()),
        include_raw=False,
        actor="owner via tests",
        now=datetime(2026, 11, 30, 12, tzinfo=UTC),
    )
    import json
    import zipfile

    with zipfile.ZipFile(io.BytesIO(exported.data)) as archive:
        names = archive.namelist()
        documents = json.loads(archive.read("documents.json"))
        report_name = next(n for n in names if n.endswith(".json") and "/evidence/" in n)
        report = json.loads(archive.read(report_name))
        summary = archive.read("summary.html").decode("utf-8")
    assert 'id="review-quality"' in summary and "items" in summary
    assert report["quality"]["reviewers"]  # how the decisions were made travels with them
    assert [d["controlRef"] for d in documents if d["mediaType"] == "application/json"] == [
        "PR.AA-05"
    ]
    assert report["schema"] == "adjudicator.access-review.v2" and report["counts"]["revoke"] == 8
    assert "@harbourline.example" not in json.dumps(report)


# ------------------------------------------------------------------- API


def _create(client: TestClient, **overrides: Any) -> Any:
    body = {
        "name": "Q4 privileged access",
        "scope": {"groups": ["privileged_roles"]},
        "dueAt": FUTURE,
    } | overrides
    return client.post("/api/access/campaigns", json=body)


def test_create_a_campaign_from_the_latest_snapshot(client: TestClient, story: Session) -> None:
    preview = client.post(
        "/api/access/campaigns/preview", json={"scope": {"groups": ["privileged_roles"]}}
    )
    assert preview.status_code == 200
    planned = preview.json()
    assert planned["takenAt"].startswith("2026-11-27") and planned["byGroup"] == {
        "privileged_roles": 13
    }
    created = _create(client)
    assert created.status_code == 201
    body = created.json()
    assert body["message"] == "Access review started with 13 items and added to the ledger."
    campaign = body["campaign"]
    assert campaign["items"] == planned["items"] == 13
    assert campaign["reviewers"] == {"privileged_roles": "IT lead"}
    assert campaign["status"] == "open" and campaign["progress"]["undecided"] == 13
    first = campaign["itemList"][0]
    # Items that a rule suggests revoking come first.
    assert first["recommendations"][0]["code"] == "disabled_role_holder"
    assert first["facts"]["enabled"] is False
    listing = client.get("/api/access/campaigns").json()
    assert [c["name"] for c in listing["campaigns"]] == ["Q4 privileged access"]


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"name": "  "}, "Give the access review a name"),
        ({"dueAt": "2020-01-01T00:00:00Z"}, "The due date must be in the future."),
        (
            {"scope": {"groups": ["groups"], "groupKeys": ["id-000000000000"]}},
            "isn't in the latest",
        ),
        ({"scope": {"groups": ["groups"], "groupKeys": []}}, "Choose at least one group"),
    ],
)
def test_create_errors_are_specific(
    client: TestClient, story: Session, overrides: dict[str, Any], message: str
) -> None:
    response = _create(client, **overrides)
    assert response.status_code == 422
    assert message in response.json()["detail"]


def test_no_snapshot_means_no_campaign(client: TestClient, engine: Engine, data_dir: Path) -> None:
    with Session(engine) as session:
        demo.ensure_demo_tenant(session, demo.load_story(), data_dir)
    response = _create(client)
    assert response.status_code == 422
    assert "adj collect identity" in response.json()["detail"]


def test_decisions_need_justifications_and_each_is_ledgered(
    client: TestClient, story: Session
) -> None:
    campaign = _create(client).json()["campaign"]
    url = f"/api/access/campaigns/{campaign['id']}"
    ids = [i["id"] for i in campaign["itemList"]]
    revoke = client.post(f"{url}/decisions", json={"itemIds": ids[:1], "decision": "revoke"})
    assert revoke.status_code == 422
    assert revoke.json()["detail"] == "A justification is required for every revocation."
    keep = client.post(f"{url}/decisions", json={"itemIds": ids[1:2], "decision": "keep"})
    assert keep.json()["detail"] == "A justification is required for keeping privileged access."
    before = _ledger_size(story)
    bulk = client.post(
        f"{url}/decisions",
        json={"itemIds": ids[1:4], "decision": "keep", "justification": "Current IT staff."},
    )
    assert bulk.status_code == 200
    assert bulk.json()["message"] == "Keep recorded for 3 items, each added to the ledger."
    entries = _entries(story, "review.decided")
    assert _ledger_size(story) == before + 3
    assert [e.payload["bulk"] for e in entries] == [True, True, True]
    assert entries[0].payload["justificationSha256"] and "Current IT" not in str(entries[0].payload)
    # The same decision again changes nothing and adds nothing.
    client.post(
        f"{url}/decisions",
        json={"itemIds": ids[1:2], "decision": "keep", "justification": "Current IT staff."},
    )
    assert _ledger_size(story) == before + 3
    info = client.post(f"{url}/decisions", json={"itemIds": ids[:1], "decision": "needs_info"})
    assert info.status_code == 200
    blocked = client.post(f"{url}/complete")
    assert blocked.status_code == 422
    assert blocked.json()["detail"] == (
        "10 items still need a keep or revoke decision before the review can be completed."
    )


def test_completing_makes_evidence_and_freezes_decisions(
    client: TestClient, story: Session
) -> None:
    campaign = _create(client).json()["campaign"]
    url = f"/api/access/campaigns/{campaign['id']}"
    ids = [i["id"] for i in campaign["itemList"]]
    client.post(
        f"{url}/decisions",
        json={"itemIds": ids[:1], "decision": "revoke", "justification": "Left."},
    )
    client.post(
        f"{url}/decisions",
        json={"itemIds": ids[1:], "decision": "keep", "justification": "Needed."},
    )
    done = client.post(f"{url}/complete")
    assert done.status_code == 200
    assert done.json()["message"] == (
        "Access review completed. Its report is now evidence for "
        "5.15, 5.18, PR.AA-05, CC6.2, CC6.3."
    )
    assert done.json()["campaign"]["status"] == "completed"
    late = client.post(
        f"{url}/decisions", json={"itemIds": ids[:1], "decision": "keep", "justification": "x"}
    )
    assert late.status_code == 422 and "completed" in late.json()["detail"]
    assert client.post(f"{url}/sheets", json={}).status_code == 422
    cov = client.get("/api/access/coverage").json()
    assert cov["summary"] == f"No new privileged access since the {_today()} review."


def _today() -> str:
    now = datetime.now(UTC)
    return f"{now.day} {now.strftime('%b %Y')}"


def test_overdue_is_computed_not_stored(story: Session, data_dir: Path) -> None:
    from adjudicator.access_review import Scope
    from adjudicator.campaigns import create_campaign

    start = datetime(2026, 11, 28, tzinfo=UTC)
    campaign = create_campaign(
        story,
        tenant=_tenant(story),
        name="Due soon",
        scope=Scope(frozenset({"privileged_roles"})),
        reviewers=None,
        due_at=start + timedelta(days=1),
        actor="t",
        data_dir=data_dir,
        now=start,
    )
    assert campaign.status == "open"
    assert effective_status(campaign, start) == "open"
    assert effective_status(campaign, start + timedelta(days=2)) == "overdue"


def test_unknown_campaign_is_404(client: TestClient, story: Session) -> None:
    response = client.get(f"/api/access/campaigns/{uuid.uuid4()}")
    assert response.status_code == 404 and "doesn't exist" in response.json()["detail"]


# ------------------------------------------------------------------ sheets


def _sheet(client: TestClient, url: str, **body: Any) -> tuple[bytes, str]:
    response = client.post(f"{url}/sheets", json=body)
    assert response.status_code == 200, response.text
    return response.content, response.headers["content-disposition"]


def _filled(data: bytes, name: str, decide: dict[int, tuple[str, str]]) -> list[SheetRow]:
    parsed = [dict(r.values) for r in read_sheet(data, name)]
    for index, (decision, why) in decide.items():
        parsed[index]["decision"], parsed[index]["justification"] = decision, why
    return [SheetRow(**{k: row.get(k, "") for k, _ in COLUMNS}) for row in parsed]


def test_xlsx_round_trip_through_the_api(client: TestClient, story: Session) -> None:
    campaign = _create(client).json()["campaign"]
    url = f"/api/access/campaigns/{campaign['id']}"
    data, disposition = _sheet(client, url, reviewer="IT lead", format="xlsx")
    assert data.startswith(b"PK") and disposition.endswith('.xlsx"')
    rows = _filled(
        data, "s.xlsx", {0: ("revoke", "Left in June."), 1: ("keep", "Still the IT lead.")}
    )
    back = write_xlsx(rows, campaign="x", due="x")
    response = client.post(
        f"{url}/sheets/import", files={"file": ("filled.xlsx", back, "application/octet-stream")}
    )
    assert response.status_code == 200, response.text
    assert (
        response.json()["message"]
        == "Imported 13 rows: 2 decisions recorded. Each is in the ledger."
    )
    items = response.json()["campaign"]["itemList"]
    assert [i["decision"] for i in items[:3]] == ["revoke", "keep", None]
    assert items[0]["decidedBy"] == "IT lead (offline sheet)"
    imported = _entries(story, "campaign.sheet_imported")
    assert imported[-1].payload["decided"] == 2


def test_a_tampered_sheet_is_refused_and_nothing_is_applied(
    client: TestClient, story: Session
) -> None:
    campaign = _create(client).json()["campaign"]
    url = f"/api/access/campaigns/{campaign['id']}"
    data, _ = _sheet(client, url, format="csv")
    rows = _filled(data, "s.csv", {0: ("keep", "Fine."), 2: ("keep", "Fine.")})
    rows[2] = SheetRow(**{**rows[2].__dict__, "access": "Helpdesk Administrator"})
    before = _ledger_size(story)
    response = client.post(
        f"{url}/sheets/import", files={"file": ("filled.csv", write_csv(rows), "text/csv")}
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail.startswith("Nothing was imported. Row 4: the row was edited")
    assert _ledger_size(story) == before
    fresh = client.get(url).json()
    assert all(i["decision"] is None for i in fresh["itemList"])


def test_a_sheet_from_another_campaign_is_refused(client: TestClient, story: Session) -> None:
    first = _create(client).json()["campaign"]
    second = _create(client, name="Another review").json()["campaign"]
    data, _ = _sheet(client, f"/api/access/campaigns/{first['id']}", format="csv")
    rows = _filled(data, "s.csv", {0: ("keep", "Fine.")})
    response = client.post(
        f"/api/access/campaigns/{second['id']}/sheets/import",
        files={"file": ("first.csv", write_csv(rows), "text/csv")},
    )
    assert response.status_code == 422
    assert "comes from another campaign" in response.json()["detail"]


def test_sheet_justification_rules_apply(client: TestClient, story: Session) -> None:
    campaign = _create(client).json()["campaign"]
    url = f"/api/access/campaigns/{campaign['id']}"
    data, _ = _sheet(client, url, format="csv")
    rows = _filled(data, "s.csv", {0: ("revoke", "")})
    response = client.post(
        f"{url}/sheets/import", files={"file": ("f.csv", write_csv(rows), "text/csv")}
    )
    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Nothing was imported. Row 2: A justification is required for every revocation."
    )


def test_unknown_reviewer_has_no_sheet(client: TestClient, story: Session) -> None:
    campaign = _create(client).json()["campaign"]
    response = client.post(
        f"/api/access/campaigns/{campaign['id']}/sheets", json={"reviewer": "Nobody"}
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "No items in this access review are assigned to “Nobody”."


# ---------------------------------------------------------------- settings


def test_settings_are_validated_and_ledgered(client: TestClient, story: Session) -> None:
    initial = client.get("/api/access/settings").json()
    assert {k: v for k, v in initial.items() if k != "breakGlassChoices"} == {
        "partnerDomains": [],
        "breakGlass": [],
        "globalAdminLimit": 4,
    }
    choices = initial["breakGlassChoices"]
    assert len(choices) == 7 and all(c["key"].startswith("id-") for c in choices)
    assert sum(1 for c in choices if c["enabled"] is False) == 1
    bad = client.put("/api/access/settings", json={"partnerDomains": ["not a domain"]})
    assert bad.status_code == 422 and "isn't a domain name" in bad.json()["detail"]
    unknown = client.put("/api/access/settings", json={"breakGlass": ["id-000000000000"]})
    assert unknown.status_code == 422 and "latest identity snapshot" in unknown.json()["detail"]
    ok = client.put(
        "/api/access/settings",
        json={"partnerDomains": ["@Partner.Example.", "partner.example"], "globalAdminLimit": 6},
    )
    saved = {k: v for k, v in ok.json().items() if k != "breakGlassChoices"}
    assert saved == {"partnerDomains": ["partner.example"], "breakGlass": [], "globalAdminLimit": 6}
    assert _entries(story, "access.settings_changed")[-1].payload["globalAdminLimit"] == 6
    chosen = client.put("/api/access/settings", json={"breakGlass": [choices[0]["key"]]})
    assert chosen.json()["breakGlass"] == [choices[0]["key"]]


def test_groups_for_scope_are_tokens(client: TestClient, story: Session) -> None:
    groups = client.get("/api/access/groups").json()["groups"]
    assert len(groups) == 24
    reception = next(g for g in groups if g["name"] == "Reception")
    assert reception["key"].startswith("id-") and reception["members"] == 11
    created = _create(
        client, scope={"groups": ["groups"], "groupKeys": [reception["key"]]}, name="Reception"
    ).json()["campaign"]
    assert created["items"] == reception["members"] + 1  # the group owner is reviewed too
    assert created["scope"] == {"groups": ["groups"], "groupKeys": [reception["key"]]}


# --------------------------------------------------------------- redaction


def test_nothing_identifying_leaves_the_access_api(client: TestClient, reviewed: Session) -> None:
    forbidden: set[str] = set()
    for day in (1, 45, 88):
        forbidden |= raw_values(raw_snapshot(day))
    forbidden = {v for v in forbidden if len(v) >= 6}
    campaign = reviewed.scalars(select(ReviewCampaign)).one()
    texts = [
        client.get("/api/access/campaigns").text,
        client.get(f"/api/access/campaigns/{campaign.id}").text,
        client.get("/api/access/coverage").text,
        client.get("/api/access/settings").text,
        client.get("/api/access/groups").text,
        client.get("/api/ledger?limit=500").text,
    ]
    text = "\n".join(texts)
    assert sorted(v for v in forbidden if v in text) == []


def test_the_overview_shows_access_review_coverage_for_the_present(
    client: TestClient, reviewed: Session
) -> None:
    access = client.get("/api/overview").json()["access"]
    assert access["summary"] == "1 privileged grant unreviewed since the 20 Oct 2026 review."
    assert access["lastReview"]["name"] == "Autumn access review"
    assert (access["privilegedUnreviewed"], access["stale"]) == (1, 1)
    assert (access["openCampaigns"], access["overdueCampaigns"]) == (0, 0)
    past = client.get("/api/overview", params={"at": "2026-10-01T00:00:00Z"}).json()
    assert past["access"] is None


def test_no_access_card_without_snapshots(
    client: TestClient, engine: Engine, data_dir: Path
) -> None:
    with Session(engine) as session:
        demo.ensure_demo_tenant(session, demo.load_story(), data_dir)
    assert client.get("/api/overview").json()["access"] is None


def test_the_demo_review_is_seeded_after_an_upload_created_the_tenant(
    engine: Engine, data_dir: Path
) -> None:
    """CI uploads one Maester run before seeding; that tenant isn't flagged as demo."""
    session = Session(engine)
    sync_catalogs(session, BUNDLE, data_dir=data_dir)
    story = demo.load_story()
    info = story["tenant"]
    session.add(
        Tenant(
            display_name=info["display_name"],
            tenant_guid=info["tenant_guid"],
            primary_domain=info["primary_domain"],
            is_demo=False,
        )
    )
    session.commit()
    assert demo.seed_identity(session, data_dir) == 3
    assert demo.seed_access_review(session, data_dir) == 1
