"""Run the analyst eval. From /api (Docker must be running):

    uv run --env-file ../.env python -m analyst.eval --live --record   # live models, manual
    uv run python -m analyst.eval                                       # replay recordings

The live run sends only SIMULATED scenario data to Groq (and Gemini on fallback). It
writes docs/analyst-eval.md; with --record it also rewrites the CI recordings.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from analyst.eval.harness import RECORDINGS, RetryingProvider, render_report, run_eval
from analyst.eval.scenarios import SCENARIOS, Scenario
from analyst.providers import GeminiProvider, GroqProvider, Provider
from analyst.replay import RecordingProvider, load_recording, replay_providers
from app.settings import DEFAULT_GEMINI_MODEL, DEFAULT_GROQ_MODEL

DOC = Path(__file__).resolve().parents[3] / "docs" / "analyst-eval.md"


def _live() -> list[Provider]:
    out: list[Provider] = []
    if key := os.environ.get("GROQ_API_KEY"):
        out.append(GroqProvider(key, os.environ.get("GROQ_MODEL") or DEFAULT_GROQ_MODEL))
    if key := os.environ.get("GEMINI_API_KEY"):
        out.append(GeminiProvider(key, os.environ.get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL))
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m analyst.eval")
    ap.add_argument("--live", action="store_true", help="call the real providers (manual only)")
    ap.add_argument("--record", action="store_true", help="with --live: rewrite recordings")
    ap.add_argument("--only", action="append", help="run only this scenario key")
    ap.add_argument("--out", type=Path, help="report path (default: docs/ for live runs)")
    ap.add_argument("--note", help="a note printed at the top of the report")
    ap.add_argument(
        "--pace",
        type=float,
        default=30.0,
        help="live runs: seconds to wait between scenarios (free-tier quotas)",
    )
    args = ap.parse_args(argv)

    scenarios = [s for s in SCENARIOS if not args.only or s.key in args.only]
    logs: dict[str, list[dict[str, Any]]] = {}
    if args.live:
        live = _live()
        if not live:
            sys.exit("Set GROQ_API_KEY and/or GEMINI_API_KEY in .env for a live run.")
        models = [f"{p.name} `{p.model}`" for p in live]

        def providers_for(s: Scenario) -> list[Provider]:
            log = logs.setdefault(s.key, [])
            return [RecordingProvider(RetryingProvider(p), log) for p in live]
    else:
        models = sorted({
            f"{e['provider']} `{e['model']}`"
            for s in scenarios for e in load_recording(RECORDINGS / f"{s.key}.json")
            if "model" in e
        })  # fmt: skip

        def providers_for(s: Scenario) -> list[Provider]:
            return list(replay_providers(load_recording(RECORDINGS / f"{s.key}.json")))

    import time

    report = run_eval(
        providers_for,
        mode="live" if args.live else "replay",
        scenarios=scenarios,
        pause=(lambda: time.sleep(args.pace)) if args.live else (lambda: None),
    )
    print(json.dumps(report.metrics(), indent=2))
    if args.live and args.record:
        RECORDINGS.mkdir(parents=True, exist_ok=True)
        for r in report.results:
            (RECORDINGS / f"{r.key}.json").write_text(json.dumps({
                "scenario": r.key,
                "note": "SIMULATED scenario. Recorded live provider replies, replayed in CI.",
                "recorded_at": report.generated_at,
                "result": {k: getattr(r, k) for k in ("verdict", "stats_verdict", "flagged",
                                                      "attempts", "provider")},
                "replies": logs.get(r.key, []),
            }, indent=1) + "\n")  # fmt: skip
    out = args.out or (DOC if args.live else None)
    if out:
        out.write_text(render_report(report, models, args.note))
        print(f"wrote {out}")


if __name__ == "__main__":  # pragma: no cover
    main()
