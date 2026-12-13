"""Risk ranking measured against the Pemberton review labels (v4 M4 bar)."""

from __future__ import annotations

import json
import re
import shutil
from datetime import timedelta
from pathlib import Path

from sqlalchemy import Engine, select

from adjudicator.access_review import ITEM_GROUPS
from adjudicator.campaigns import create_campaign, parse_scope, update_settings
from adjudicator.models import Principal, ReviewItem
from adjudicator.redaction import token
from adjudicator.risk_labels import measure

ROOT = Path(__file__).resolve().parents[3]
PARTNERS = [
    "harbor-freight-audit.example",
    "northgate-consulting.example",
    "swiftlane-couriers.example",
    "ledgerwise-accounting.example",
    "bluecrate-it.example",
]  # scripts/fixtures/generate_pemberton.py
LABELS = json.loads((ROOT / "fixtures/pemberton-identity/review-labels.json").read_text("utf-8"))


def test_ranking_against_labels_matches_the_published_numbers(
    engine: Engine, data_dir: Path
) -> None:
    from test_workload import AT, _pemberton

    # The tenant's own rules (payments) sit in the data folder, as they would for a real tenant.
    (data_dir / "sod").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "fixtures/pemberton-sod/sod-rules.toml", data_dir / "sod")
    session, snapshot, tenant = _pemberton(engine, data_dir)
    # Configured as a real tenant would be: break-glass accounts and partner domains marked.
    salt = tenant.redaction_salt
    names = {token("name", n, salt) for n in ("Emergency Access 01", "Emergency Access 02")}
    break_glass = [
        token("id", p.object_id, salt)
        for p in session.scalars(select(Principal).where(Principal.snapshot_id == snapshot.id))
        if p.display_name_redacted in names
    ]
    assert len(break_glass) == 2
    update_settings(
        session,
        tenant=tenant,
        partner_domains=PARTNERS,
        break_glass_keys=break_glass,
        global_admin_limit=4,
        actor="tests",
        data_dir=data_dir,
    )
    campaign = create_campaign(
        session,
        tenant=tenant,
        name="Full review",
        scope=parse_scope(list(ITEM_GROUPS), None),
        reviewers=None,
        due_at=AT + timedelta(days=14),
        actor="tests",
        data_dir=data_dir,
        now=AT,
        snapshot=snapshot,  # type: ignore[arg-type]
    )
    items = (
        session.query(ReviewItem).filter_by(campaign_id=campaign.id).order_by(ReviewItem.position)
    )
    rows = [(i.principal_object_id, i.resource_name, i.facts["risk"]["level"]) for i in items]
    result = measure(rows, LABELS)

    # Every planted tier-0 route and conflict is flagged.
    assert not [m for m in result.missed if "planted" in m], result.missed
    assert result.recall >= 0.95 and result.precision >= 0.9

    # The queue puts flagged items first within each group.
    by_group: dict[str, list[str]] = {}
    for item in (
        session.query(ReviewItem).filter_by(campaign_id=campaign.id).order_by(ReviewItem.position)
    ):
        by_group.setdefault(item.item_group, []).append(item.facts["risk"]["level"])
    order = {"high": 0, "elevated": 1, "routine": 2}
    for levels in by_group.values():
        assert levels == sorted(levels, key=order.__getitem__)

    # docs/risk.md publishes exactly these numbers.
    docs = (ROOT / "docs/risk.md").read_text("utf-8")
    published = re.search(
        r"\| (\d+) \| (\d+) \| (\d+) \| (\d+) \| (\d+) \| (\d+) \| (\d+\.\d) % \| (\d+\.\d) % \|",
        docs,
    )
    assert published, "docs/risk.md has no results row"
    expected = (
        result.items,
        result.labelled_act,
        result.flagged,
        result.true_positive,
        result.false_positive,
        result.false_negative,
        f"{100 * result.precision:.1f}",
        f"{100 * result.recall:.1f}",
    )
    got = tuple(int(g) if i < 6 else g for i, g in enumerate(published.groups()))
    assert got == expected, (got, expected, result.missed, result.false_alarms)
