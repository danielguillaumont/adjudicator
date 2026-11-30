from datetime import UTC, datetime, timedelta

from adjudicator.reviews import ReviewedSnapshot, review_state

NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)


def test_unchanged_and_fresh_review_is_current() -> None:
    snapshot = ReviewedSnapshot("a" * 64, NOW - timedelta(days=10), freshness_days=90)
    state = review_state(snapshot, "a" * 64, now=NOW)
    assert state.status == "current" and state.is_current and state.reasons == ()


def test_changed_fingerprint_is_stale_with_explanation() -> None:
    snapshot = ReviewedSnapshot("a" * 64, NOW, freshness_days=90)
    state = review_state(
        snapshot, "b" * 64, now=NOW, change_description="MS.AAD.3.1v1 changed from pass to fail"
    )
    assert state.status == "stale"
    assert [r.code for r in state.reasons] == ["fingerprint_changed"]
    assert "pass to fail" in state.reasons[0].message


def test_expired_review_is_stale_at_exact_boundary() -> None:
    snapshot = ReviewedSnapshot("a" * 64, NOW - timedelta(days=90), freshness_days=90)
    state = review_state(snapshot, "a" * 64, now=NOW)
    assert [r.code for r in state.reasons] == ["expired"]


def test_both_triggers_are_reported_and_naive_datetimes_are_utc() -> None:
    snapshot = ReviewedSnapshot("a" * 64, datetime(2026, 1, 1), freshness_days=30)
    state = review_state(snapshot, "c" * 64, now=NOW)
    assert {r.code for r in state.reasons} == {"fingerprint_changed", "expired"}


def test_no_freshness_window_never_expires() -> None:
    snapshot = ReviewedSnapshot("a" * 64, datetime(2000, 1, 1, tzinfo=UTC))
    assert review_state(snapshot, "a" * 64, now=NOW).is_current
