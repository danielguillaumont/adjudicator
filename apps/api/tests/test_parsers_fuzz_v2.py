"""Hypothesis fuzzing of the v2 parsers (v2 bars): Maester multi-tenant reports and
Microsoft TCM collections. Any input either parses or is refused with ParseError."""

from __future__ import annotations

import contextlib
import json
from typing import Any

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_parsers import json_values, maester_like

from adjudicator.parsers import ParseError, maester, parse_runs_for_tool, tcm

FUZZ = settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
GUIDS = st.sampled_from(
    [
        "d5ffead2-0555-4abc-b5f0-734ccd124d13",
        "3c9e1f47-8b2d-4e6a-9f05-7d1a2b4c6e80",
        "not-a-guid",
    ]
)

merged_like = st.fixed_dictionaries(
    {
        "Tenants": st.one_of(
            json_values,
            st.lists(
                st.one_of(
                    json_values,
                    maester_like.map(lambda d: d),
                    st.builds(lambda d, g: {**d, "TenantId": g}, maester_like, GUIDS),
                ),
                max_size=4,
            ),
        ),
        "CurrentVersion": json_values,
        "EndOfJson": st.one_of(st.just("EndOfJson"), json_values),
    }
)

resource = st.fixed_dictionaries(
    {
        "displayName": json_values,
        "resourceType": st.one_of(
            st.sampled_from(
                [
                    "microsoft.entra.conditionalaccesspolicy",
                    "microsoft.aad.authenticationmethodpolicy",
                    "microsoft.exchange.accepteddomain",
                    "Bad Type!",
                ]
            ),
            json_values,
        ),
        "properties": json_values,
    }
)
tcm_like = st.fixed_dictionaries(
    {
        "schema": st.one_of(st.just("adjudicator.tcm-raw/1"), json_values),
        "tenantId": st.one_of(GUIDS, json_values),
        "takenAt": st.one_of(st.just("2026-10-02T06:30:00Z"), json_values),
        "monitors": st.one_of(
            json_values,
            st.lists(
                st.fixed_dictionaries(
                    {
                        "id": st.one_of(GUIDS, json_values),
                        "displayName": json_values,
                        "status": st.one_of(st.sampled_from(["active", "inactive"]), json_values),
                        "baseline": st.one_of(
                            json_values,
                            st.fixed_dictionaries({"resources": st.lists(resource, max_size=3)}),
                        ),
                    }
                ),
                max_size=3,
            ),
        ),
        "monitoringResults": st.one_of(json_values, st.lists(json_values, max_size=3)),
        "drifts": st.one_of(
            json_values,
            st.lists(
                st.fixed_dictionaries(
                    {
                        "id": json_values,
                        "monitorId": st.one_of(GUIDS, json_values),
                        "resourceType": json_values,
                        "status": st.one_of(st.sampled_from(["active", "fixed"]), json_values),
                        "driftedProperties": json_values,
                    }
                ),
                max_size=3,
            ),
        ),
        "missing": json_values,
    }
)


@FUZZ
@given(st.binary(max_size=400))
def test_fuzz_bytes_never_crash_the_v2_parsers(data: bytes) -> None:
    with contextlib.suppress(ParseError):
        maester.parse_merged(data)
    with contextlib.suppress(ParseError):
        tcm.parse(data)


@FUZZ
@given(merged_like)
def test_fuzz_merged_maester_reports(document: dict[str, Any]) -> None:
    try:
        runs = parse_runs_for_tool("maester", json.dumps(document).encode())
    except ParseError:
        return
    assert runs
    guids = [r.tenant_guid for r in runs]
    # Every tenant is identifiable and appears once (ADR 0018).
    assert len(runs) == 1 or (all(guids) and len(set(guids)) == len(guids))
    for run in runs:
        assert run.results and all(r.check_ref.startswith("maester:") for r in run.results)


@FUZZ
@given(tcm_like)
def test_fuzz_tcm_collections(document: dict[str, Any]) -> None:
    try:
        run = tcm.parse(json.dumps(document).encode())
    except ParseError:
        return
    refs = [r.check_ref for r in run.results]
    assert len(refs) == len(set(refs))
    for ref in refs:
        assert ref.startswith("tcm:microsoft.") and not ref.startswith("tcm:microsoft.aad.")
