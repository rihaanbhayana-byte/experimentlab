"""Write the Playground's precomputed results (simulator/precomputed/*.json.gz, D-061).

    uv run python -m scripts.precompute_playground

Runs every day of every scenario through the real pipeline (app.playground.Engine.
compute_all -> analytics + results.analyze) and saves the responses. Rerun after any
change to the scenarios, the generator or the results pipeline; tests/test_playground.py
fails until the files match the engine again. SIMULATED data only.
"""

from __future__ import annotations

from app.playground import Engine
from simulator.scenarios import SCENARIOS


def main() -> None:
    for scenario in SCENARIOS.values():
        e = Engine(scenario)
        e.precomputed_path().parent.mkdir(parents=True, exist_ok=True)
        data = e.dump_precomputed(e.compute_all())
        e.precomputed_path().write_bytes(data)
        print(f"[Simulated] {scenario.id}: {e.max_day} days, {len(data):,} bytes")


if __name__ == "__main__":  # pragma: no cover
    main()
