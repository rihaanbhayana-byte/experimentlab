"""Run the analyst eval. From /api (Docker must be running):

    # MANUAL ONLY: live calls on SIMULATED scenarios, one provider, recording each reply.
    uv run --env-file ../.env python -m analyst.eval --live --provider groq --resume
    uv run --env-file ../.env python -m analyst.eval --live --provider gemini --resume

    # Rebuild docs/analyst-eval.md: the copy-the-verdict baseline plus every recording,
    # replayed exactly (no keys, no network).
    uv run python -m analyst.eval --report

Free tiers are small (Groq: 200k tokens/day). A live run stops at the first scenario its
provider can't answer and keeps what it recorded; `--resume` skips scenarios already
recorded for that provider, so a full column can be built over several days (D-040).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from analyst.eval.harness import (
    PROVIDERS,
    Column,
    CopyTheVerdict,
    RetryingProvider,
    load_entries,
    recording_path,
    render_report,
    run_column,
    scenario_databases,
    write_recording,
)
from analyst.eval.scenarios import SCENARIOS, Scenario
from analyst.providers import GeminiProvider, GroqProvider, Provider
from analyst.replay import RecordingProvider, replay_providers
from app.settings import DEFAULT_GEMINI_MODEL, DEFAULT_GROQ_MODEL

DOC = Path(__file__).resolve().parents[3] / "docs" / "analyst-eval.md"


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")


def live_provider(name: str) -> Provider:
    if name == "groq" and (key := os.environ.get("GROQ_API_KEY")):
        return GroqProvider(key, os.environ.get("GROQ_MODEL") or DEFAULT_GROQ_MODEL)
    if name == "gemini" and (key := os.environ.get("GEMINI_API_KEY")):
        return GeminiProvider(key, os.environ.get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL)
    sys.exit(f"Set {name.upper()}_API_KEY in .env for a live {name} run.")


def recorded_model(provider: str) -> str | None:
    for s in SCENARIOS:
        for e in load_entries(provider, s.key) or []:
            if "model" in e:
                return str(e["model"])
    return None


def build_report(fresh: Any, notes: list[str]) -> str:
    """Baseline over every scenario, plus each provider over its recorded scenarios."""
    quiet: Any = lambda _: None  # noqa: E731
    columns = [run_column(fresh(), lambda _: [CopyTheVerdict()], name="baseline",
                          model="copy-the-verdict", log=quiet)]  # fmt: skip
    for provider in PROVIDERS:
        recorded = [s for s in SCENARIOS if load_entries(provider, s.key) is not None]
        model = recorded_model(provider)
        if not recorded or model is None:
            continue

        def replay(s: Scenario, provider: str = provider) -> list[Any]:
            return list(replay_providers(load_entries(provider, s.key) or [], (provider,)))

        columns.append(run_column(fresh(), replay, name=provider, model=model,
                                  scenarios=recorded, log=quiet))  # fmt: skip
        if len(recorded) < len(SCENARIOS):
            notes.append(f"{provider.capitalize()} has run {len(recorded)} of "
                         f"{len(SCENARIOS)} scenarios so far (free-tier quota); the rest "
                         "follow with `--resume`.")  # fmt: skip
    return render_report(columns, generated=_now(), notes=notes)


def run_live(fresh: Any, provider: str, resume: bool, only: list[str] | None,
             pace: float) -> Column:  # fmt: skip
    p = live_provider(provider)
    todo = [s for s in SCENARIOS
            if (not only or s.key in only)
            and not (resume and recording_path(provider, s.key).exists())]  # fmt: skip
    print(f"[Simulated] {provider} ({p.model}): {len(todo)} scenario(s) to run")
    logs: dict[str, list[dict[str, Any]]] = {}

    def providers_for(s: Scenario) -> list[Provider]:
        log = logs.setdefault(s.key, [])
        return [RecordingProvider(RetryingProvider(p), log)]

    def save(r: Any) -> None:
        write_recording(provider, r, logs[r.key], _now())

    column = run_column(
        fresh(), providers_for, name=provider, model=p.model, scenarios=todo,
        pause=lambda: time.sleep(pace), stop_on_unavailable=True, on_result=save,
        log=lambda line: print(line, flush=True),
    )  # fmt: skip
    print(json.dumps(column.metrics(), indent=2))
    return column


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m analyst.eval")
    ap.add_argument("--live", action="store_true", help="call a real provider (manual only)")
    ap.add_argument("--provider", choices=PROVIDERS, help="with --live: which provider")
    ap.add_argument("--resume", action="store_true", help="skip scenarios already recorded")
    ap.add_argument("--only", action="append", help="run only this scenario key")
    ap.add_argument(
        "--pace",
        type=float,
        default=30.0,
        help="live runs: seconds between scenarios (per-minute quotas)",
    )
    ap.add_argument("--report", action="store_true", help="rewrite docs/analyst-eval.md")
    ap.add_argument("--note", action="append", default=[], help="a note for the report")
    ap.add_argument("--out", type=Path, default=DOC, help="report path")
    args = ap.parse_args(argv)
    if args.live and not args.provider:
        ap.error("--live needs --provider")
    if not (args.live or args.report):
        ap.error("choose --live --provider ... and/or --report")

    with scenario_databases() as fresh:
        if args.live:
            run_live(fresh, args.provider, args.resume, args.only, args.pace)
        if args.report or args.live:
            args.out.write_text(build_report(fresh, list(args.note)))
            print(f"wrote {args.out}")


if __name__ == "__main__":  # pragma: no cover
    main()
