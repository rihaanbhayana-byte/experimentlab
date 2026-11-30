"""Record the Playground's fallback AI answers (simulator/recorded_answers.json, D-058).

    uv run --env-file ../.env python -m scripts.record_playground_answers      # MANUAL ONLY

SPENDS FREE-TIER LLM QUOTA: one live analyst run per (scenario, prompt) below, 12 in all
(Groq first, then Gemini). Run it only when asked. The answers are served, labeled
"Recorded answer", when the Playground's daily live budget is used up or no provider
answers. Each recording is for one checkpoint day per scenario (the day the scenario
teaches its lesson) and is reused, labeled with its day, for nearby days. Existing
recordings are kept; only missing ones are recorded, so the script can resume.
Everything recorded is about SIMULATED data.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from analyst import build_providers, run_job
from analyst.tools import ToolContext
from app import playground as pg
from app.playground_routes import RECORDED_PATH, load_recorded
from app.settings import Settings

# The day each scenario is most likely to be asked about.
CHECKPOINTS = {"early-winner": 2, "hidden-cost": 8, "real-win": 14}


def main() -> None:
    providers = build_providers(Settings.from_env())
    if not providers:
        raise SystemExit("No AI provider configured: set GROQ_API_KEY or GEMINI_API_KEY in .env")
    recorded = load_recorded()
    have = {(r["scenario"], r["day"], r["prompt"]) for r in recorded}
    for sid, day in CHECKPOINTS.items():
        e = pg.engine(sid)
        for prompt, text in pg.PROMPTS.items():
            if (sid, day, prompt) in have:
                continue
            ctx = ToolContext(exp=e.experiment(), results_fn=lambda e=e, day=day: e.results(day),
                              visitor_request=None if prompt == "explain" else text)  # fmt: skip
            run = run_job("analysis", ctx, providers).to_dict()
            recorded.append({
                "scenario": sid, "seed": e.scenario.seed, "day": day, "prompt": prompt,
                "revision": pg.ANSWER_REVISION, "recorded_at": datetime.now(UTC).isoformat(),
                "run": run,
            })  # fmt: skip
            RECORDED_PATH.write_text(json.dumps(recorded, indent=1, default=str) + "\n")
            print(f"[Simulated] {sid} day {day} {prompt}: {run['provider']} "
                  f"{run['verdict']} flagged={run['flagged']}")  # fmt: skip


if __name__ == "__main__":  # pragma: no cover
    main()
