"""Segments and heavy-user concentration through the API (D-038, D-039).

Experiments are SIMULATED copies of eval scenarios with their own keys and salts.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from analyst.eval.scenarios import SCENARIOS
from scripts import seed_demo

pytestmark = pytest.mark.db

BY_KEY = {s.key: s.demo for s in SCENARIOS}
SEG, HEAVY, BROAD = "seg-api-only-win", "seg-api-heavy", "seg-api-broad"


@pytest.fixture(scope="module")
def seeded(database_url: str) -> None:
    demos = [
        dataclasses.replace(BY_KEY["eval-segment-only-win"], key=SEG, salt="segApi01"),
        dataclasses.replace(BY_KEY["eval-heavy-users-lift"], key=HEAVY, salt="segApi02"),
        dataclasses.replace(BY_KEY["eval-broad-mean-lift"], key=BROAD, salt="segApi03"),
    ]
    with psycopg.connect(database_url, autocommit=True) as conn:
        for d in demos:
            seed_demo.seed_one(conn, d, datetime.now(UTC), lambda _: None)


def _comparison(client: TestClient, key: str) -> dict[str, Any]:
    r = client.get(f"/experiments/{key}/results")
    assert r.status_code == 200, r.text
    return dict(r.json()["comparisons"][0])


def test_segment_breakdown_is_exploratory_and_adjusted(client: TestClient, seeded: None) -> None:
    c = _comparison(client, SEG)
    assert c["decision"]["verdict"] == "dont_ship"  # the overall, pre-registered reading
    segs = {s["segment"]: s for s in c["segments"]}
    assert set(segs) == {"desktop", "mobile"}
    assert segs["mobile"]["diff"] > 0.05 and segs["mobile"]["significant_adjusted"] is True
    assert segs["desktop"]["significant_adjusted"] is False
    for s in segs.values():
        assert s["adjusted_p_value"] >= s["p_value"]
    assert c["segment_note"].startswith("Exploratory")
    assert sum(s["n_control"] + s["n_treatment"] for s in segs.values()) == sum(
        a["n_units"] for a in client.get(f"/experiments/{SEG}/results").json()["arms"]
    )
    memo = client.get(f"/experiments/{SEG}/memo").json()["markdown"]
    assert "## Segments (exploratory)" in memo and "BH-adjusted p" in memo


def test_no_segments_for_unsegmented_experiments(client: TestClient, seeded: None) -> None:
    c = _comparison(client, HEAVY)
    assert c["segments"] == [] and c["segment_note"] is None


def test_heavy_user_lift_warns_and_broad_lift_passes(client: TestClient, seeded: None) -> None:
    heavy = _comparison(client, HEAVY)
    assert heavy["primary"]["significant"] is True
    assert heavy["concentration"]["status"] == "warn"
    assert heavy["concentration"]["details"]["n_removed_per_arm"][1] > 0
    broad = _comparison(client, BROAD)
    assert broad["primary"]["significant"] is True
    assert broad["concentration"]["status"] == "pass"
    memo = client.get(f"/experiments/{HEAVY}/memo").json()["markdown"]
    assert "| Concentration | Warn |" in memo


def test_proportion_primaries_have_no_concentration_check(client: TestClient, seeded: None) -> None:
    assert _comparison(client, SEG)["concentration"] is None
