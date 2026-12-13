"""Measure risk ranking against a labelled review (v4 M4).

Pure: takes planned review items (principal object ID, resource name, risk level)
and labels, returns the confusion counts, precision and recall. "Flagged" means
a level above Routine.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Measured:
    items: int
    labelled_act: int
    flagged: int
    true_positive: int
    false_positive: int
    false_negative: int
    missed: tuple[str, ...]  # "name: resource (why)" for every false negative
    false_alarms: tuple[str, ...] = ()  # "object ID: resource" for every false positive

    @property
    def precision(self) -> float:
        return self.true_positive / self.flagged if self.flagged else 0.0

    @property
    def recall(self) -> float:
        return self.true_positive / self.labelled_act if self.labelled_act else 0.0


def act_set(labels: Mapping[str, Any]) -> tuple[set[str], dict[tuple[str, str], str]]:
    every = {str(p["objectId"]) for p in labels["actOnEveryGrantOf"]}
    grants = {
        (str(g["objectId"]), str(g["resource"])): f"{g['name']}: {g['resource']} ({g['why']})"
        for g in labels["actOnGrant"]
    }
    return every, grants


def measure(items: Iterable[tuple[str, str, str]], labels: Mapping[str, Any]) -> Measured:
    """``items``: (principal object ID, resource name, risk level) for a full review."""
    every, grants = act_set(labels)
    seen_grants: set[tuple[str, str]] = set()
    total = act = flagged = tp = fp = 0
    missed: list[str] = []
    alarms: list[str] = []
    for object_id, resource, level in items:
        total += 1
        key = (object_id, resource)
        is_act = object_id in every or key in grants
        seen_grants.add(key)
        is_flagged = level != "routine"
        act += is_act
        flagged += is_flagged
        if is_act and is_flagged:
            tp += 1
        elif is_flagged:
            fp += 1
            alarms.append(f"{object_id}: {resource}")
        elif is_act:
            missed.append(grants.get(key, f"{object_id}: {resource} (account)"))
    absent = [why for key, why in grants.items() if key not in seen_grants]
    if absent:
        raise ValueError(f"Labelled grants aren't in the review: {', '.join(sorted(absent))}")
    return Measured(
        total, act, flagged, tp, fp, act - tp, tuple(sorted(missed)), tuple(sorted(alarms))
    )
