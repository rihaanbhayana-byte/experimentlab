"""A cold start serves the first /overview from saved summaries (D-063).

On Render's 0.1 CPU, computing every experiment's results takes ~15 s. A fresh API process
(a wake-up) must answer the first /overview in under 2 s by loading the summaries the last
process saved, recomputing only what changed. Here "slow" is simulated: in the second
process, computing results takes 15 s, so any recomputation would blow the 2 s budget.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import results, store
from app.main import create_app
from app.schemas import ExperimentCreate
from app.settings import Settings
from simulator.generate import COLUMNS, generate
from simulator.scenarios import SCENARIOS
from tests.factories import ADMIN_TOKEN

pytestmark = pytest.mark.db
Conn = psycopg.Connection[Any]
KEY = "cold-start-check"
SLOW_S = 15.0


def _started_experiment_with_events(conn: Conn) -> None:
    """A running experiment with real events (the Playground generator, one day)."""
    try:
        store.get_experiment(conn, KEY)
        return
    except store.NotFoundError:
        pass
    s = SCENARIOS["real-win"]
    store.create_experiment(conn, ExperimentCreate.model_validate({
        "key": KEY, "name": "Cold start check", "is_simulated": True,
        "variants": [{"key": "control", "weight": 5000}, {"key": "treatment", "weight": 5000}],
        "preregistration": s.preregistration,
    }), salt=s.salt)  # fmt: skip
    store.lock(conn, KEY)
    store.start(conn, KEY)
    row = conn.execute("select id from experiments where key = %s", (KEY,)).fetchone()
    assert row is not None
    frame = generate(s, 1, row[0])

    def plain(v: Any) -> Any:
        v = v.item() if hasattr(v, "item") else v
        return None if isinstance(v, float) and v != v else v

    with conn.transaction(), conn.cursor() as cur, cur.copy(
        f"COPY events ({', '.join(COLUMNS)}) FROM STDIN"
    ) as copy:  # fmt: skip
        for r in frame.itertuples(index=False):
            copy.write_row([plain(v) for v in r])


def _client(database_url: str) -> TestClient:
    return TestClient(create_app(Settings(database_url=database_url, admin_token=ADMIN_TOKEN)))


@pytest.fixture
def first_process(database_url: str, conn: Conn) -> Iterator[dict[str, Any]]:
    """The process before the server slept: it computes and saves every summary."""
    _started_experiment_with_events(conn)
    with _client(database_url) as c:
        yield c.get("/overview").json()


def test_first_overview_after_a_cold_start_is_served_from_saved_summaries(
    database_url: str, conn: Conn, first_process: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    saved = conn.execute("select count(*) from summary_cache where key = %s", (KEY,)).fetchone()
    assert saved == (1,)

    calls: list[str] = []
    real = results.analyze

    def slow_analyze(con: Any, exp: Any, *a: Any, **k: Any) -> Any:
        calls.append(exp.key)
        time.sleep(SLOW_S)
        return real(con, exp, *a, **k)

    monkeypatch.setattr(results, "analyze", slow_analyze)
    with _client(database_url) as c:  # the new process, after waking
        t0 = time.monotonic()
        r = c.get("/overview")
        elapsed = time.monotonic() - t0
        assert r.status_code == 200
        assert elapsed < 2.0, f"first /overview took {elapsed:.1f} s"
        assert calls == []  # nothing recomputed
        assert r.json()["counts"] == first_process["counts"]
        assert r.json()["attention"] == first_process["attention"]
        t0 = time.monotonic()
        assert c.get("/experiments").status_code == 200
        assert time.monotonic() - t0 < 2.0 and calls == []


def test_a_changed_experiment_is_recomputed_and_resaved(
    database_url: str, conn: Conn, first_process: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    before = conn.execute("select fingerprint from summary_cache where key = %s", (KEY,)).fetchone()
    store.record_view(conn, KEY, 500)  # a new result view changes the fingerprint
    calls: list[str] = []
    real = results.analyze
    monkeypatch.setattr(results, "analyze",
                        lambda con, exp, *a, **k: calls.append(exp.key) or real(con, exp, *a, **k))  # fmt: skip
    with _client(database_url) as c:
        assert c.get("/overview").status_code == 200
    assert calls == [KEY]  # only the changed experiment
    after = conn.execute("select fingerprint from summary_cache where key = %s", (KEY,)).fetchone()
    assert after != before


def test_saved_summaries_from_other_code_are_ignored(
    database_url: str, conn: Conn, first_process: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.main as main

    monkeypatch.setattr(main, "code_revision", lambda: "a-different-deploy")
    calls: list[str] = []
    real = results.analyze
    monkeypatch.setattr(results, "analyze",
                        lambda con, exp, *a, **k: calls.append(exp.key) or real(con, exp, *a, **k))  # fmt: skip
    with _client(database_url) as c:
        assert c.get("/overview").status_code == 200
    assert KEY in calls  # recomputed: the saved rows came from other code


def test_purging_removes_saved_summaries_of_purged_experiments(conn: Conn) -> None:
    conn.execute(
        "insert into summary_cache (key, fingerprint, revision, summary)"
        " values ('v00000000-gone', '[]', 'r', '{}') on conflict (key) do nothing"
    )
    store.purge_expired_sandboxes(conn)
    gone = conn.execute("select count(*) from summary_cache where key = 'v00000000-gone'")
    assert gone.fetchone() == (0,)
