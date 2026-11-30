"""Personal sandboxes (design.md §7, migration 006, D-050).

Authorization matrix over actors: the owner (admin token), sandbox A, sandbox B, an
expired sandbox and anonymous. Each sandbox sees the shared (owner) experiments read-only
plus its own; another sandbox's experiments are a 404 and never appear in its lists.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import store
from app.main import SANDBOX_GONE, SANDBOX_ONLY_OWNER, create_app
from app.settings import Settings
from tests import factories
from tests.factories import ADMIN_TOKEN, AUTH

pytestmark = pytest.mark.db
Conn = psycopg.Connection[Any]
OFFLINE = {"variant": "treatment", "metric_key": "signup", "eval_name": "judge",
           "offline_delta": 0.02, "offline_se": 0.01, "same_scale": True}  # fmt: skip


@pytest.fixture(scope="module")
def sc(database_url: str) -> Iterator[TestClient]:
    app = create_app(
        Settings(database_url=database_url, admin_token=ADMIN_TOKEN, sandboxes_per_hour=1000)
    )
    with TestClient(app) as c:
        yield c


def _sandbox(c: TestClient) -> dict[str, str]:
    r = c.post("/visitor")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["max_experiments"] == store.SANDBOX_LIMIT and len(body["token"]) >= 40
    return {"Authorization": f"Visitor {body['token']}"}


def _expired(conn: Conn) -> dict[str, str]:
    token = f"expired-{uuid.uuid4().hex}"
    import hashlib

    store.create_sandbox(conn, hashlib.sha256(token.encode()).hexdigest(),
                         datetime.now(UTC) - timedelta(minutes=1))  # fmt: skip
    return {"Authorization": f"Visitor {token}"}


def _create(c: TestClient, who: dict[str, str], **kw: Any) -> dict[str, Any]:
    r = c.post("/experiments", json=factories.experiment(**kw), headers=who)
    assert r.status_code == 201, r.text
    return dict(r.json())


def _keys(c: TestClient, who: dict[str, str]) -> dict[str, set[str]]:
    return {
        "list": {s["key"] for s in c.get("/experiments", headers=who).json()},
        "overview": {a["key"] for a in c.get("/overview", headers=who).json()["attention"]},
        "activity": {a["experiment_key"] for a in
                     c.get("/activity?limit=100", headers=who).json()},
        "offline": {r["experiment_key"] for r in
                    c.get("/offline-online", headers=who).json()["rows"]},
    }  # fmt: skip


def test_a_sandbox_creates_namespaced_simulated_experiments(sc: TestClient) -> None:
    a = _sandbox(sc)
    exp = _create(sc, a, key="checkout-test", is_simulated=False)
    assert exp["key"].startswith("v") and exp["key"].endswith("-checkout-test")
    assert exp["is_sandbox"] is True and exp["is_simulated"] is True  # forced: rule 5
    owner = _create(sc, AUTH)
    assert owner["is_sandbox"] is False and owner["is_simulated"] is False
    # Without a token, the token error comes before body validation (as before sandboxes).
    r = sc.post("/experiments", json={"name": "incomplete"})
    assert r.status_code == 401
    # Keys leave room for the namespace.
    r = sc.post("/experiments", json=factories.experiment(key="k" * 54), headers=a)
    assert r.status_code == 422 and "at most 53" in r.text


def test_the_full_lifecycle_works_in_a_sandbox_without_an_admin_token(sc: TestClient) -> None:
    a = _sandbox(sc)
    key = _create(sc, a)["key"]
    path = f"/experiments/{key}"
    assert sc.put(f"{path}/preregistration", json=factories.prereg(hypothesis="Edited"),
                  headers=a).status_code == 200  # fmt: skip
    assert sc.post(f"{path}/offline-evals", json=OFFLINE, headers=a).status_code == 201
    assert sc.post(f"{path}/preregistration/lock", headers=a).json()["status"] == "locked"
    amend = {"reason": "Clarify", "preregistration": factories.prereg(hypothesis="Clarified")}
    assert sc.post(f"{path}/preregistration/amendments", json=amend, headers=a).status_code == 201
    assert sc.post(f"{path}/start", headers=a).json()["status"] == "running"
    assert sc.get(f"{path}/results", headers=a).status_code in (200, 409)
    assert sc.get(f"{path}/memo", headers=a).status_code in (200, 409)
    assert sc.post(f"{path}/stop", headers=a).json()["status"] == "stopped"


def test_authorization_matrix(sc: TestClient, conn: Conn) -> None:
    a, b, expired, anon = _sandbox(sc), _sandbox(sc), _expired(conn), {}
    mine = _create(sc, a)["key"]
    sc.post(f"/experiments/{mine}/offline-evals", json=OFFLINE, headers=a)
    sc.post(f"/experiments/{mine}/preregistration/lock", headers=a)
    shared = _create(sc, AUTH)["key"]

    reads = [f"/experiments/{mine}", f"/experiments/{mine}/config",
             f"/experiments/{mine}/offline-evals",
             f"/experiments/{mine}/analyst/latest?job=critique"]  # fmt: skip
    for path in reads:
        assert sc.get(path, headers=a).status_code == 200, path
        assert sc.get(path, headers=AUTH).status_code == 200, path  # the owner can open it
        assert sc.get(path, headers=b).status_code == 404, path
        assert sc.get(path, headers=anon).status_code == 404, path
        r = sc.get(path, headers=expired)
        assert r.status_code == 401 and r.json()["detail"] == SANDBOX_GONE, path

    writes = [("put", f"/experiments/{mine}/preregistration", factories.prereg()),
              ("post", f"/experiments/{mine}/start", None)]  # fmt: skip
    for method, path, body in writes:
        assert getattr(sc, method)(path, json=body, headers=b).status_code == 404, path
        assert getattr(sc, method)(path, json=body, headers=anon).status_code == 401, path
        r = getattr(sc, method)(path, json=body, headers=AUTH)
        assert r.status_code == 403 and "personal sandbox" in r.text, path

    # A sandbox sees shared experiments but can't change them.
    assert sc.get(f"/experiments/{shared}", headers=a).status_code == 200
    r = sc.put(f"/experiments/{shared}/preregistration", json=factories.prereg(), headers=a)
    assert r.status_code == 403 and "shared example" in r.text
    assert sc.post(f"/experiments/{shared}/preregistration/lock", headers=a).status_code == 403
    assert sc.get(f"/experiments/{shared}", headers=AUTH).json()["status"] == "draft"

    # The AI reviewer and conclude stay owner-only.
    for path in (f"/experiments/{mine}/analyst/critique", f"/experiments/{shared}/conclude"):
        r = sc.post(path, json={"decision": "ship", "rationale": "x", "decided_by": "me"}
                    if path.endswith("conclude") else None, headers=a)  # fmt: skip
        assert r.status_code == 403 and r.json()["detail"] == SANDBOX_ONLY_OWNER, path

    # Lists are filtered by the actor.
    seen = {who: _keys(sc, h) for who, h in
            {"a": a, "b": b, "anon": anon, "owner": AUTH}.items()}  # fmt: skip
    assert mine in seen["a"]["list"] and shared in seen["a"]["list"]
    assert mine in seen["a"]["activity"]  # locked
    for who in ("b", "anon", "owner"):
        for name, keys in seen[who].items():
            assert mine not in keys, (who, name)
        assert shared in seen[who]["list"]
    assert sc.get("/experiments", headers=expired).status_code == 401


def test_sandbox_limit(sc: TestClient) -> None:
    a = _sandbox(sc)
    for _ in range(store.SANDBOX_LIMIT):
        _create(sc, a)
    r = sc.post("/experiments", json=factories.experiment(), headers=a)
    assert r.status_code == 409 and "5 experiments" in r.text


def test_new_sandboxes_are_rate_limited(database_url: str) -> None:
    app = create_app(Settings(database_url=database_url, sandboxes_per_hour=2))
    with TestClient(app) as c:
        assert [c.post("/visitor").status_code for _ in range(3)] == [201, 201, 429]


def test_database_rules(sc: TestClient, conn: Conn) -> None:
    a = _sandbox(sc)
    key = _create(sc, a)["key"]
    sc.post(f"/experiments/{key}/preregistration/lock", headers=a)
    sc.post(f"/experiments/{key}/start", headers=a)
    # Real traffic can't land in a sandbox: the ingest path is refused by a trigger.
    with pytest.raises(psycopg.errors.RestrictViolation, match="does not accept ingested"):
        conn.execute(
            "insert into events (event_id, experiment_id, type, unit_id, name, value, client_ts)"
            " select %s, id, 'track', 'u1', 'signup', 1, now() from experiments where key = %s",
            (uuid.uuid4(), key),
        )
    # Sandbox rows are simulated even when written directly.
    ws = store.experiment_workspace(conn, key)
    direct = factories.experiment()
    from app.schemas import ExperimentCreate

    out = store.create_experiment(conn, ExperimentCreate.model_validate(direct), workspace_id=ws)
    assert out.is_simulated and out.is_sandbox
    # Workspaces can't be changed or deleted, and experiments can't move between them.
    for sql in ("update workspaces set expires_at = now() + interval '9 days' where id = %s",
                "delete from workspaces where id = %s"):  # fmt: skip
        with pytest.raises(psycopg.errors.RestrictViolation):
            conn.execute(sql, (ws,))
    with pytest.raises(psycopg.errors.RestrictViolation):
        conn.execute("update experiments set workspace_id = %s where key = %s",
                     (store.OWNER_WORKSPACE, key))  # fmt: skip
    owner = conn.execute("select count(*) from workspaces where kind = 'owner'").fetchone()
    assert owner == (1,)


def test_health_reports_database_and_ai(sc: TestClient) -> None:
    body = sc.get("/health").json()
    assert body["database"] == "ok"
    assert body["ai"] == {"configured": False, "providers": []}  # no keys in tests

    class DownPool:
        def connection(self, timeout: float) -> Any:
            raise psycopg.OperationalError("down")

    state = sc.app.state  # type: ignore[attr-defined]
    pool, state.pool = state.pool, DownPool()
    try:
        r = sc.get("/health")
    finally:
        state.pool = pool
    assert r.status_code == 200 and r.json()["database"] == "unreachable"
