r"""Store a fictional day-95 identity snapshot in which two Global Administrator roles are gone.

Used only to record the v1.1 release GIF (apps/web/e2e/release-gif.spec.ts). The GIF's
access review revokes Global Administrator from the user promoted on day 70 and from the
disabled account; this "next snapshot" lets Adjudicator verify both revocations. It
replays the recorded day-88 Graph responses minus those two role assignments through the
real collector, so nothing is invented beyond the removals.

It never runs against a real tenant, and refuses any tenant that isn't the fictional demo.
It writes to the database in ADJ_DATABASE_URL / ADJ_DATA_DIR (the throwaway e2e API's,
read from ADJ_E2E_STATE_FILE when set):

    PowerShell:  apps\api\.venv\Scripts\python scripts\demo\later_snapshot.py
    bash:        apps/api/.venv/bin/python scripts/demo/later_snapshot.py
"""

from __future__ import annotations

import copy
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DAY_88 = ROOT / "fixtures" / "harbourline-identity" / "snapshot-day-088.json"
TAKEN_AT = "2026-12-04T05:30:00Z"  # day 95
# Fictional users: Jordan Vale, made Global Administrator on day 70, and Pat Lindqvist,
# whose account is disabled but still held the role.
REMOVED_FROM = frozenset(
    {"11a8786f-06b3-5fb2-bceb-ca5c97104ed5", "928d0809-5841-5541-a7f7-03ccd35c5ee6"}
)
GLOBAL_ADMINISTRATOR = "62e90394-69f5-4237-9190-012177145e10"
ROLE_ASSIGNMENTS = "/v1.0/roleManagement/directory/roleAssignments"


def day_95_recording(day_88: dict[str, Any]) -> dict[str, Any]:
    """The day-88 recording with those two Global Administrator assignments removed."""
    recording = copy.deepcopy(day_88)
    recording["day"] = 95
    recording["takenAt"] = TAKEN_AT
    removed = 0
    for url, response in recording["responses"].items():
        if not url.startswith(ROLE_ASSIGNMENTS):
            continue
        rows = response["body"]["value"]
        kept = [
            r
            for r in rows
            if not (
                r.get("principalId") in REMOVED_FROM
                and r.get("roleDefinitionId") == GLOBAL_ADMINISTRATOR
            )
        ]
        removed += len(rows) - len(kept)
        response["body"]["value"] = kept
    if removed != len(REMOVED_FROM):
        raise ValueError(
            f"expected to remove {len(REMOVED_FROM)} role assignments, removed {removed}"
        )
    return recording


def main() -> int:
    state_file = os.environ.get("ADJ_E2E_STATE_FILE")
    if state_file:
        state = json.loads(Path(state_file).read_text(encoding="utf-8"))
        os.environ["ADJ_DATA_DIR"] = state["dataDir"]
        os.environ["ADJ_DATABASE_URL"] = state["databaseUrl"]

    from adjudicator.config import get_settings
    from adjudicator.database import get_session_factory
    from adjudicator.demo import ACTOR
    from adjudicator.graph_client import GraphClient
    from adjudicator.graph_replay import load_recording, replay_transport
    from adjudicator.identity_collect import collect, fixed_clock
    from adjudicator.identity_store import store_snapshot
    from adjudicator.models import Tenant
    from sqlalchemy import select

    recording = day_95_recording(load_recording(DAY_88))
    taken_at = datetime.fromisoformat(TAKEN_AT.replace("Z", "+00:00"))
    settings = get_settings()
    with get_session_factory()() as session:
        tenant = session.scalars(select(Tenant).where(Tenant.is_demo.is_(True))).first()
        if tenant is None:
            print("error: only the fictional demo tenant can get this snapshot.", file=sys.stderr)
            return 2
        transport = replay_transport(recording)
        with GraphClient(lambda: "demo", transport=transport, sleep=lambda _s: None) as client:
            raw = collect(client, tenant_guid=str(tenant.tenant_guid), clock=fixed_clock(taken_at))
        outcome = store_snapshot(
            session, tenant=tenant, raw=raw, data_dir=settings.data_dir, actor=ACTOR
        )
        print(f"Day-95 snapshot stored (created: {outcome.created}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
