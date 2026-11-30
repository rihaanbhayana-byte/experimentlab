"""Record real Playground API responses as dashboard test fixtures (D-058).

    uv run python -m scripts.record_playground_fixtures      # needs Docker running

Starts a throwaway Postgres, plays "The early winner" through the API as a visitor (days 1
and 2, "Explain this" on day 2, an early "Ship it"), and saves each response to
web/src/test/fixtures/playground-*.json. Everything is SIMULATED and labeled so by the API.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from testcontainers.community.postgres import PostgresContainer

from app.main import create_app
from app.migrate import apply_migrations
from app.settings import Settings

OUT = Path(__file__).resolve().parents[2] / "web" / "src" / "test" / "fixtures"
RUN_ID = "11111111-2222-4333-8444-555555555555"  # fixed, so fixtures don't churn


def _save(name: str, body: Any, run_id: str | None = None) -> None:
    text = json.dumps(body, indent=2, sort_keys=True)
    if run_id:
        text = text.replace(run_id, RUN_ID)
    (OUT / f"playground-{name}.json").write_text(text + "\n", encoding="utf-8")


def main() -> None:
    with PostgresContainer("postgres:17-alpine", driver=None) as pg:
        url = pg.get_connection_url()
        apply_migrations(url)
        with TestClient(create_app(Settings(database_url=url), providers=[])) as c:
            who = {"Authorization": f"Visitor {c.post('/visitor').json()['token']}"}
            _save("scenarios", c.get("/playground/scenarios").json())
            run = c.post("/playground/runs", json={"scenario": "early-winner"}, headers=who).json()
            rid = run["id"]
            _save("run", run, rid)
            for day in (1, 2):
                _save(
                    f"day{day}",
                    c.get(f"/playground/runs/{rid}/days/{day}", headers=who).json(),
                    rid,
                )
            explain = c.post(f"/playground/runs/{rid}/explain",
                             json={"day": 2, "prompt": "explain"}, headers=who).json()  # fmt: skip
            _save("explain", explain, rid)
            reveal = c.post(f"/playground/runs/{rid}/decision",
                            json={"decision": "launch", "day": 2}, headers=who).json()  # fmt: skip
            _save("reveal", reveal, rid)
    print(f"[Simulated] wrote playground fixtures to {OUT}")


if __name__ == "__main__":  # pragma: no cover
    main()
