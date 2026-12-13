"""Review-quality evidence for a stored campaign (v4 M5): decisions from the ledger."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator.models import LedgerEntry, ReviewCampaign, ReviewItem
from adjudicator.review_quality import (
    CampaignQuality,
    Decision,
    PastDecision,
    Streak,
    assess_campaign,
    keep_streak,
)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def campaign_decisions(session: Session, campaign: ReviewCampaign) -> list[Decision]:
    """Every ``review.decided`` event of the campaign, oldest first."""
    risk = {str(i.id): ((i.facts or {}).get("risk") or {}).get("level") for i in campaign.items}
    out: list[Decision] = []
    rows = session.scalars(
        select(LedgerEntry)
        .where(
            LedgerEntry.entry_type == "review.decided", LedgerEntry.tenant_id == campaign.tenant_id
        )
        .order_by(LedgerEntry.seq)
    )
    wanted = str(campaign.id)
    for entry in rows:
        payload = entry.payload or {}
        if payload.get("campaignId") != wanted:
            continue
        # Entries from before v4 M5 have no decidedAt; the entry's own time is close.
        stamp = payload.get("decidedAt")
        at = datetime.fromisoformat(stamp) if stamp else entry.created_at
        item_id = str(payload.get("itemId"))
        out.append(
            Decision(
                item_id=item_id,
                actor=entry.actor,
                at=_aware(at),
                decision=str(payload.get("decision")),
                via=str(payload.get("via") or "app"),
                bulk=bool(payload.get("bulk")),
                risk_level=risk.get(item_id),
            )
        )
    return out


def _streaks(session: Session, campaign: ReviewCampaign) -> dict[str, Streak]:
    earlier = list(
        session.scalars(
            select(ReviewCampaign).where(
                ReviewCampaign.tenant_id == campaign.tenant_id,
                ReviewCampaign.status == "completed",
                ReviewCampaign.id != campaign.id,
            )
        )
    )
    history: dict[str, list[PastDecision]] = {}
    for past in earlier:
        if past.completed_at is None:
            continue
        for item in session.scalars(select(ReviewItem).where(ReviewItem.campaign_id == past.id)):
            if item.decision and item.decided_by:
                history.setdefault(item.grant_fingerprint, []).append(
                    PastDecision(_aware(past.completed_at), item.decided_by, item.decision)
                )
    when = _aware(campaign.completed_at or datetime.now(UTC))
    out: dict[str, Streak] = {}
    for item in campaign.items:
        if not (item.decision and item.decided_by):
            continue
        before = [h for h in history.get(item.grant_fingerprint, []) if h.completed_at < when]
        streak = keep_streak(before, PastDecision(when, item.decided_by, item.decision))
        if streak is not None:
            out[str(item.id)] = streak
    return out


def campaign_quality(session: Session, campaign: ReviewCampaign) -> CampaignQuality:
    return CampaignQuality(
        reviewers=assess_campaign(campaign_decisions(session, campaign)),
        streaks=_streaks(session, campaign),
    )
