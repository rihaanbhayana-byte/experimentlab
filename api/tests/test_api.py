"""HTTP API: create → edit draft → lock → config → amend, plus auth and validation."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.prereg import canonical_json, chain_sha256, sha256_hex
from app.settings import Settings
from assignment import assign
from tests import factories
from tests.factories import AUTH

pytestmark = pytest.mark.db


def _create(client: TestClient, **overrides: Any) -> dict[str, Any]:
    r = client.post("/experiments", json=factories.experiment(**overrides), headers=AUTH)
    assert r.status_code == 201, r.text
    return r.json()


def _lock(client: TestClient, key: str) -> dict[str, Any]:
    r = client.post(f"/experiments/{key}/preregistration/lock", headers=AUTH)
    assert r.status_code == 200, r.text
    return r.json()


# --- auth ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer wrong"}, {"Authorization": factories.ADMIN_TOKEN}],
)
def test_writes_require_admin_token(client: TestClient, headers: dict[str, str]) -> None:
    key = factories.new_key()
    calls = [
        client.post("/experiments", json=factories.experiment(key=key), headers=headers),
        client.put(f"/experiments/{key}/preregistration", json=factories.prereg(), headers=headers),
        client.post(f"/experiments/{key}/preregistration/lock", headers=headers),
        client.post(
            f"/experiments/{key}/preregistration/amendments",
            json={"reason": "x", "preregistration": factories.prereg()},
            headers=headers,
        ),
    ]
    for r in calls:
        assert r.status_code == 401
        assert r.headers["www-authenticate"] == "Bearer"
    assert client.get(f"/experiments/{key}").status_code == 404  # nothing was created


def test_writes_disabled_without_configured_token(database_url: str) -> None:
    app = create_app(Settings(database_url=database_url, admin_token=None))
    with TestClient(app) as c:
        r = c.post("/experiments", json=factories.experiment(), headers=AUTH)
        assert r.status_code == 503
        health = c.get("/health").json()
        assert health["status"] == "ok" and health["api_revision"] >= 2  # D-049


# --- lifecycle -------------------------------------------------------------------------


def test_create_returns_draft(client: TestClient) -> None:
    body = _create(client, is_simulated=True)
    assert body["is_simulated"] is True
    assert body["variants"] == factories.VARIANTS
    pre = body["preregistration"]
    assert pre["status"] == "draft"
    assert pre["integrity"] == "draft"
    assert pre["sha256"] is None
    assert pre["planned_sample_size"] is None
    assert pre["document"]["mde"] == 0.02
    assert "salt" not in body  # the salt is only served with the locked config


def test_duplicate_key_conflicts(client: TestClient) -> None:
    key = factories.new_key()
    _create(client, key=key)
    r = client.post("/experiments", json=factories.experiment(key=key), headers=AUTH)
    assert r.status_code == 409
    assert "already exists" in r.json()["detail"]


def test_config_requires_lock(client: TestClient) -> None:
    key = _create(client)["key"]
    r = client.get(f"/experiments/{key}/config")
    assert r.status_code == 409
    assert "no locked pre-registration" in r.json()["detail"]


def test_draft_can_be_edited_until_locked(client: TestClient) -> None:
    key = _create(client)["key"]
    r = client.put(
        f"/experiments/{key}/preregistration", json=factories.prereg(mde=0.03), headers=AUTH
    )
    assert r.status_code == 200
    assert r.json()["preregistration"]["document"]["mde"] == 0.03

    locked = _lock(client, key)["preregistration"]
    assert locked["status"] == "locked"
    assert locked["document"]["mde"] == 0.03

    r = client.put(
        f"/experiments/{key}/preregistration", json=factories.prereg(mde=0.05), headers=AUTH
    )
    assert r.status_code == 409
    assert "locked" in r.json()["detail"]
    after = client.get(f"/experiments/{key}").json()["preregistration"]
    assert after["document"]["mde"] == 0.03
    assert after["sha256"] == locked["sha256"]


def test_lock_hash_matches_independently_built_document(client: TestClient) -> None:
    key = _create(client)["key"]
    pre = _lock(client, key)["preregistration"]
    config = client.get(f"/experiments/{key}/config").json()

    expected_doc = {
        "schema_version": 1,
        "experiment": {"key": key, "salt": config["salt"], "variants": factories.VARIANTS},
        "preregistration": {
            **factories.PREREG,
            "secondary_metrics": [
                {**m, "baseline": None, "sigma": None, "quantile": None}
                for m in factories.PREREG["secondary_metrics"]
            ],
            "primary_metric": {
                **factories.PREREG["primary_metric"],
                "sigma": None,
                "quantile": None,
            },
            "planned_total_units": None,
        },
        "planned_sample_size": {
            "method": "computed",
            "total_units": 7682,
            "per_variant": {"control": 3841, "treatment": 3841},
            "control_variant": "control",
        },
    }
    assert pre["sha256"] == sha256_hex(canonical_json(expected_doc))
    assert pre["current_sha256"] == pre["sha256"]
    assert pre["integrity"] == "verified"
    assert pre["planned_sample_size"]["total_units"] == 7682
    assert config["preregistration_sha256"] == pre["sha256"]


def test_lock_twice_conflicts(client: TestClient) -> None:
    key = _create(client)["key"]
    first = _lock(client, key)["preregistration"]["sha256"]
    r = client.post(f"/experiments/{key}/preregistration/lock", headers=AUTH)
    assert r.status_code == 409
    assert client.get(f"/experiments/{key}").json()["preregistration"]["sha256"] == first


def test_config_after_lock_assigns_like_the_sdk(client: TestClient) -> None:
    three_way = [
        {"key": "control", "weight": 3334},
        {"key": "variant-b", "weight": 3333},
        {"key": "variant-c", "weight": 3333},
    ]
    key = _create(client, variants=three_way)["key"]
    _lock(client, key)
    config = client.get(f"/experiments/{key}/config").json()
    assert set(config) == {"experiment_key", "salt", "variants", "preregistration_sha256"}
    assert config["experiment_key"] == key
    assert config["variants"] == three_way
    assert len(config["salt"]) == 16
    counts = {v["key"]: 0 for v in three_way}
    for i in range(3000):
        counts[assign(config["salt"], config["variants"], f"visitor-{i}")] += 1
    assert all(800 < n < 1200 for n in counts.values()), counts


def test_salts_are_unique_per_experiment(client: TestClient) -> None:
    salts = set()
    for _ in range(5):
        key = _create(client)["key"]
        _lock(client, key)
        salts.add(client.get(f"/experiments/{key}/config").json()["salt"])
    assert len(salts) == 5


def test_amendments_chain_and_update_the_document(client: TestClient) -> None:
    key = _create(client)["key"]
    r = client.post(
        f"/experiments/{key}/preregistration/amendments",
        json={"reason": "too early", "preregistration": factories.prereg()},
        headers=AUTH,
    )
    assert r.status_code == 409  # must lock first

    lock_sha = _lock(client, key)["preregistration"]["sha256"]
    config_before = client.get(f"/experiments/{key}/config").json()

    r = client.post(
        f"/experiments/{key}/preregistration/amendments",
        json={"reason": "Raise MDE: traffic is lower than planned", "preregistration": factories.prereg(mde=0.03)},
        headers=AUTH,
    )  # fmt: skip
    assert r.status_code == 201, r.text
    pre = r.json()["preregistration"]
    assert pre["sha256"] == lock_sha  # the original lock hash never changes
    assert pre["document"]["mde"] == 0.03
    assert pre["planned_sample_size"]["total_units"] < 7682  # recomputed for the larger MDE
    [a1] = pre["amendments"]
    assert a1["seq"] == 1
    assert a1["previous_sha256"] == lock_sha
    assert pre["current_sha256"] == a1["sha256"]
    assert pre["integrity"] == "verified"

    r = client.post(
        f"/experiments/{key}/preregistration/amendments",
        json={"reason": "Switch to sequential analysis", "preregistration": factories.prereg(mde=0.03, analysis_method="sequential")},
        headers=AUTH,
    )  # fmt: skip
    pre = r.json()["preregistration"]
    a1_again, a2 = pre["amendments"]
    assert a1_again == a1
    assert a2["seq"] == 2
    assert a2["previous_sha256"] == a1["sha256"]
    assert pre["document"]["analysis_method"] == "sequential"

    # Amendments never change assignment.
    assert client.get(f"/experiments/{key}/config").json() == config_before


def test_amendment_hash_covers_reason(client: TestClient, conn: Any) -> None:
    key = _create(client)["key"]
    lock_sha = _lock(client, key)["preregistration"]["sha256"]
    client.post(
        f"/experiments/{key}/preregistration/amendments",
        json={"reason": "documented reason", "preregistration": factories.prereg()},
        headers=AUTH,
    )
    row = conn.execute(
        "select a.canonical, a.sha256 from preregistration_amendments a"
        " join experiments e on e.id = a.experiment_id where e.key = %s",
        (key,),
    ).fetchone()
    doc = json.loads(row[0])
    assert doc["amendment"] == {"seq": 1, "reason": "documented reason"}
    assert row[1] == chain_sha256(lock_sha, row[0])


# --- validation and errors -------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        factories.experiment(variants=[{"key": "a", "weight": 6000}, {"key": "b", "weight": 5000}]),
        factories.experiment(preregistration=factories.prereg(mde=-0.02)),
        factories.experiment(key="Not Valid"),
        {**factories.experiment(), "unexpected": 1},
    ],
)
def test_invalid_create_payloads(client: TestClient, body: dict[str, Any]) -> None:
    assert client.post("/experiments", json=body, headers=AUTH).status_code == 422


@pytest.mark.parametrize(
    "raw",
    [
        # Python's json module accepts NaN; the model must still reject it.
        '"mde": NaN',
        # A lone surrogate can't be stored as UTF-8.
        '"hypothesis": "bad \\ud800 text"',
        # Postgres can't store NUL in text/jsonb.
        '"hypothesis": "nul \\u0000 byte"',
    ],
)
def test_unstorable_values_rejected(client: TestClient, raw: str) -> None:
    body = json.dumps(factories.experiment())
    field = raw.split(":")[0]
    start = body.index(field)
    end = body.index(",", start)
    tampered = body[:start] + raw + body[end:]
    r = client.post(
        "/experiments", content=tampered, headers={**AUTH, "Content-Type": "application/json"}
    )
    assert r.status_code == 422, r.text


def test_not_found_and_bad_keys(client: TestClient) -> None:
    missing = factories.new_key()
    assert client.get(f"/experiments/{missing}").status_code == 404
    assert client.get(f"/experiments/{missing}/config").status_code == 404
    assert (
        client.post(f"/experiments/{missing}/preregistration/lock", headers=AUTH).status_code == 404
    )
    assert client.get("/experiments/Bad_Key").status_code == 422


def test_integrity_failure_is_reported(client: TestClient, database_url: str) -> None:
    """If stored data is tampered with behind the triggers' back, reads say so."""
    import psycopg

    key = _create(client)["key"]
    _lock(client, key)
    with psycopg.connect(database_url, autocommit=True) as c:
        # Simulate an out-of-band edit by a superuser who disabled the triggers.
        c.execute("alter table preregistrations disable trigger preregistrations_guard_update")
        try:
            c.execute(
                "update preregistrations set canonical = replace(canonical, '0.02', '0.01')"
                " where experiment_id = (select id from experiments where key = %s)",
                (key,),
            )
        finally:
            c.execute("alter table preregistrations enable trigger preregistrations_guard_update")
    assert client.get(f"/experiments/{key}").json()["preregistration"]["integrity"] == "failed"


# --- lifecycle (phase 3) ---------------------------------------------------------------


def test_lifecycle_start_and_stop(client: TestClient) -> None:
    key = _create(client)["key"]
    body = client.get(f"/experiments/{key}").json()
    assert (body["status"], body["started_at"], body["stopped_at"]) == ("draft", None, None)

    r = client.post(f"/experiments/{key}/start", headers=AUTH)
    assert r.status_code == 409
    assert "status: draft" in r.json()["detail"]
    r = client.post(f"/experiments/{key}/stop", headers=AUTH)
    assert r.status_code == 409

    assert _lock(client, key)["status"] == "locked"
    r = client.post(f"/experiments/{key}/start", headers=AUTH)
    assert r.status_code == 200
    running = r.json()
    assert running["status"] == "running"
    assert running["started_at"] is not None and running["stopped_at"] is None
    assert client.post(f"/experiments/{key}/start", headers=AUTH).status_code == 409

    r = client.post(f"/experiments/{key}/stop", headers=AUTH)
    assert r.status_code == 200
    stopped = r.json()
    assert stopped["status"] == "stopped"
    assert stopped["stopped_at"] >= stopped["started_at"]
    # Stopping is final: no restart, no second stop.
    assert client.post(f"/experiments/{key}/start", headers=AUTH).status_code == 409
    assert client.post(f"/experiments/{key}/stop", headers=AUTH).status_code == 409
    # Config stays available (assignment is stable), and amendments are still allowed.
    assert client.get(f"/experiments/{key}/config").status_code == 200


def test_lifecycle_requires_admin_and_existing_experiment(client: TestClient) -> None:
    key = _create(client)["key"]
    _lock(client, key)
    assert client.post(f"/experiments/{key}/start").status_code == 401
    assert client.post(f"/experiments/{key}/stop").status_code == 401
    missing = factories.new_key()
    assert client.post(f"/experiments/{missing}/start", headers=AUTH).status_code == 404
    assert client.get(f"/experiments/{key}").json()["status"] == "locked"
