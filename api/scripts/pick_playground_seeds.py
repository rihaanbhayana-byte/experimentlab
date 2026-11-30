"""Pick the stored seed for each Playground scenario (simulator/scenarios.py).

    uv run python -m scripts.pick_playground_seeds

The truth (rates, latency, effect sizes) is fixed in the scenario; only the seed is
searched, in order from 0, for the first one whose data shows what the scenario teaches:

  early-winner  true effect 0; the naive p-value is below 0.05 with a lift of at least
                2 points on day 2, and the planned-sample result is not significant
                (what a peeker sees, and why it's wrong)
  hidden-cost   at the planned sample: primary significant and the latency guardrail
                failed (the stats verdict is a tradeoff)
  real-win      not significant on any of days 1-5, significant at the planned sample
                (it needs patience)

Every check runs the real pipeline (app.playground.Engine -> app.results.analyze).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable

from app.playground import Engine
from simulator.scenarios import SCENARIOS


def _sig(e: Engine, day: int) -> tuple[bool, float]:
    p = e.results(day).comparisons[0].primary
    return bool(p.significant) and (p.diff or 0) > 0, p.diff or 0.0


def early_winner(e: Engine) -> bool:
    sig, diff = _sig(e, 2)
    return sig and diff >= 0.02 and not _sig(e, e.planned_day)[0]


def hidden_cost(e: Engine) -> bool:
    return e.results(e.planned_day).verdict == "tradeoff"


def real_win(e: Engine) -> bool:
    return not any(_sig(e, d)[0] for d in range(1, 6)) and _sig(e, e.planned_day)[0]


RULES: dict[str, Callable[[Engine], bool]] = {
    "early-winner": early_winner, "hidden-cost": hidden_cost, "real-win": real_win,
}  # fmt: skip


def pick(scenario_id: str, limit: int = 2000) -> int:
    for seed in range(limit):
        e = Engine(dataclasses.replace(SCENARIOS[scenario_id], seed=seed))
        if RULES[scenario_id](e):
            return seed
    raise SystemExit(f"no seed below {limit} qualifies for {scenario_id}")


def main() -> None:
    for sid in RULES:
        print(f"{sid}: seed {pick(sid)}")


if __name__ == "__main__":  # pragma: no cover
    main()
