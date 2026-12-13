"""Review-quality evidence (v4 M5): pace, bulk use, rubber-stamp flags and keep streaks."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from adjudicator import demo
from adjudicator.campaigns import complete, create_campaign, decide, parse_scope
from adjudicator.catalogs import load_bundle
from adjudicator.config import get_settings
from adjudicator.frameworks import sync_catalogs
from adjudicator.models import Tenant
from adjudicator.review_quality import (
    Decision,
    PastDecision,
    assess_reviewer,
    keep_streak,
)

T = datetime(2026, 11, 2, 9, 0, tzinfo=UTC)


def decisions(
    n: int,
    *,
    gap: float,
    decision: str = "keep",
    bulk: bool = False,
    via: str = "app",
    risk: str = "routine",
) -> list[Decision]:
    return [
        Decision(f"i{k}", "ana", T + timedelta(seconds=gap * k), decision, via, bulk, risk)
        for k in range(n)
    ]


def codes(q: object) -> list[str]:
    return [f.code for f in q.flags]  # type: ignore[attr-defined]


def test_a_careful_reviewer_has_no_flags() -> None:
    ds = decisions(30, gap=40)
    ds[3] = Decision("i3", "ana", ds[3].at, "revoke", "app", False, "high")
    q = assess_reviewer("ana", ds)
    assert codes(q) == [] and not q.rubber_stamp
    assert (q.kept, q.revoked, q.median_seconds) == (29, 1, 40.0)


def test_keeping_everything_fast_is_a_rubber_stamp() -> None:
    q = assess_reviewer("ana", decisions(30, gap=2))
    assert codes(q) == ["all_kept", "fast"] and q.rubber_stamp


def test_keeping_everything_in_bulk_is_a_rubber_stamp_and_names_high_risk() -> None:
    q = assess_reviewer("ana", decisions(25, gap=0, bulk=True, risk="high"))
    assert codes(q) == ["all_kept", "mostly_bulk", "high_risk_kept_in_bulk"] and q.rubber_stamp
    assert q.flags[2].text == "25 high-risk items kept in a bulk action."


def test_keeping_everything_slowly_is_flagged_but_not_a_rubber_stamp() -> None:
    q = assess_reviewer("ana", decisions(30, gap=60))
    assert codes(q) == ["all_kept"] and not q.rubber_stamp


def test_small_reviews_and_sheet_imports_dont_get_pace_flags() -> None:
    assert codes(assess_reviewer("ana", decisions(10, gap=1))) == []
    sheet = assess_reviewer("ana", decisions(30, gap=0, via="sheet"))
    assert sheet.median_seconds is None and codes(sheet) == ["all_kept"] and not sheet.rubber_stamp


def test_a_changed_mind_counts_once() -> None:
    ds = decisions(20, gap=30)
    ds.append(Decision("i0", "ana", T + timedelta(hours=1), "revoke", "app", False, "routine"))
    q = assess_reviewer("ana", ds)
    assert (q.items, q.decisions, q.kept, q.revoked) == (20, 21, 19, 1)


def test_keep_streaks() -> None:
    def past(days: int, who: str = "ana", d: str = "keep") -> PastDecision:
        return PastDecision(T - timedelta(days=days), who, d)

    now = PastDecision(T, "ana", "keep")
    streak = keep_streak([past(270), past(180), past(90)], now)
    assert streak is not None and streak.reviews == 4
    assert streak.text() == "Kept by the same reviewer 4 reviews running."
    assert keep_streak([past(90)], now) is None
    assert keep_streak([past(180), past(90, who="ben")], now) is None
    assert keep_streak([past(180), past(90)], PastDecision(T, "ana", "revoke")) is None


def test_completed_report_carries_quality_and_ledger_has_decision_times(
    engine: Engine, data_dir: Path
) -> None:
    session = Session(engine)
    sync_catalogs(session, load_bundle(get_settings().catalog_dir), data_dir=data_dir)
    demo.seed_identity(session, data_dir)
    tenant = session.query(Tenant).filter_by(is_demo=True).one()
    start = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
    campaign = create_campaign(
        session,
        tenant=tenant,
        name="Groups",
        scope=parse_scope(["groups", "guests"], None),
        reviewers=None,
        due_at=start + timedelta(days=7),
        actor="owner",
        data_dir=data_dir,
        now=start,
    )
    items = sorted(campaign.items, key=lambda i: i.position)
    assert len(items) >= 20
    for n, item in enumerate(items):
        justification = "Still needed." if item.privileged else None
        decide(
            session,
            tenant=tenant,
            campaign=campaign,
            item_ids=[item.id],
            decision="keep",
            justification=justification,
            actor="ana@harbourline.example",
            data_dir=data_dir,
            now=start + timedelta(seconds=n),
        )
    complete(session, tenant=tenant, campaign=campaign, actor="owner", data_dir=data_dir)
    import json

    from adjudicator.artifacts import read_blob
    from adjudicator.models import Artifact

    artifact = session.get(Artifact, campaign.report_sha256)
    assert artifact is not None
    report = json.loads(read_blob(data_dir, artifact))
    assert report["schema"] == "adjudicator.access-review.v2"
    quality = report["quality"]
    [reviewer] = quality["reviewers"]
    assert reviewer["rubberStamp"] is True
    assert "harbourline.example" not in json.dumps(quality)
    assert [f["code"] for f in reviewer["flags"]][:2] == ["all_kept", "fast"]
    assert quality["rubberStamps"] == [reviewer["actor"]]
    assert all(i["risk"] in {"high", "elevated", "routine"} for i in report["items"])


def test_streaks_across_completed_reviews(engine: Engine, data_dir: Path) -> None:
    from adjudicator.review_quality_store import campaign_quality

    session = Session(engine)
    sync_catalogs(session, load_bundle(get_settings().catalog_dir), data_dir=data_dir)
    demo.seed_identity(session, data_dir)
    tenant = session.query(Tenant).filter_by(is_demo=True).one()
    start = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
    last = None
    for quarter in range(3):
        when = start + timedelta(days=quarter)
        campaign = create_campaign(
            session,
            tenant=tenant,
            name=f"Guests {quarter}",
            scope=parse_scope(["guests"], None),
            reviewers=None,
            due_at=when + timedelta(days=7),
            actor="owner",
            data_dir=data_dir,
            now=when,
        )
        decide(
            session,
            tenant=tenant,
            campaign=campaign,
            item_ids=[i.id for i in campaign.items],
            decision="keep",
            justification="Partner contract runs to 2027.",
            actor="owner",
            data_dir=data_dir,
            now=when,
        )
        complete(
            session, tenant=tenant, campaign=campaign, actor="owner", data_dir=data_dir, now=when
        )
        last = campaign
    assert last is not None
    quality = campaign_quality(session, last)
    assert set(quality.streaks) == {str(i.id) for i in last.items}
    assert {s.reviews for s in quality.streaks.values()} == {3}


def test_delegation_reminders_and_quality_via_the_api(
    client: object, engine: Engine, data_dir: Path
) -> None:
    from fastapi.testclient import TestClient

    from adjudicator.models import LedgerEntry

    assert isinstance(client, TestClient)
    session = Session(engine)
    sync_catalogs(session, load_bundle(get_settings().catalog_dir), data_dir=data_dir)
    demo.seed_identity(session, data_dir)
    tenant = session.query(Tenant).filter_by(is_demo=True).one()
    campaign = create_campaign(
        session,
        tenant=tenant,
        name="Guests",
        scope=parse_scope(["guests", "groups"], None),
        reviewers=None,
        due_at=datetime.now(UTC) + timedelta(days=7),
        actor="owner",
        data_dir=data_dir,
    )
    ids = [str(i.id) for i in sorted(campaign.items, key=lambda i: i.position)]
    base = f"/api/access/campaigns/{campaign.id}"

    moved = client.post(f"{base}/delegate", json={"itemIds": ids[:2], "toReviewer": "Office lead"})
    assert moved.status_code == 200, moved.text
    assert moved.json()["message"] == "2 items delegated to Office lead, ledgered."
    again = client.post(f"{base}/delegate", json={"itemIds": ids[:2], "toReviewer": "Office lead"})
    assert again.status_code == 422 and "already with Office lead" in again.json()["detail"]

    reminded = client.post(f"{base}/reminders")
    assert reminded.status_code == 200
    assert reminded.json()["reviewers"]["Office lead"] == 2
    assert "doesn't send it" in reminded.json()["message"]

    decided = client.post(
        f"{base}/decisions",
        json={"itemIds": ids[:1], "decision": "revoke", "justification": "Left."},
    )
    assert decided.status_code == 200
    blocked = client.post(f"{base}/delegate", json={"itemIds": ids[:1], "toReviewer": "Someone"})
    assert blocked.status_code == 422 and "already have a decision" in blocked.json()["detail"]

    quality = client.get(f"{base}/quality").json()
    assert quality["rules"]["minItems"] == 20
    assert quality["reviewers"][0]["revoked"] == 1 and quality["rubberStamps"] == []

    types = [e.entry_type for e in session.query(LedgerEntry).order_by(LedgerEntry.seq)]
    assert "campaign.delegated" in types and "campaign.reminded" in types
