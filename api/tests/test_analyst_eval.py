"""The analyst eval harness over SIMULATED scenarios (D-035, D-040). Needs Docker; no keys.

1. The copy-the-verdict baseline is wrong exactly on the scenarios marked as traps, so the
   scenario set can tell a skeptic from a rubber stamp.
2. Every recorded live run replays exactly (verdict, flag, attempts), so the numbers in
   docs/analyst-eval.md are reproducible in CI.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from analyst.eval.harness import (
    PROVIDERS,
    Column,
    CopyTheVerdict,
    load_entries,
    recording_path,
    render_report,
    run_column,
    scenario_databases,
)
from analyst.eval.scenarios import SCENARIOS, Scenario
from analyst.replay import replay_providers

pytestmark = pytest.mark.db

QUIET: Callable[[str], None] = lambda _: None  # noqa: E731


@pytest.fixture(scope="module")
def fresh() -> Iterator[Callable[[], str]]:
    with scenario_databases() as f:
        yield f


@pytest.fixture(scope="module")
def baseline(fresh: Callable[[], str]) -> Column:
    return run_column(fresh(), lambda _: [CopyTheVerdict()], name="baseline",
                      model="copy-the-verdict", log=QUIET)  # fmt: skip


def test_scenario_set_shape() -> None:
    keys = [s.key for s in SCENARIOS]
    assert len(keys) == len(set(keys)) == 33
    assert {s.expected for s in SCENARIOS} == {"Launch", "Iterate", "Kill", "Keep collecting"}
    assert sum(s.trap for s in SCENARIOS) == 7
    held = [s for s in SCENARIOS if s.held_out]
    assert len(held) == 8 and all(s.key.startswith("eval-ho-") for s in held)
    assert SCENARIOS[-8:] == held  # appended after the tuned set


def test_baseline_is_wrong_exactly_on_the_traps(baseline: Column) -> None:
    by_key = {r.key: r for r in baseline.results}
    assert set(by_key) == {s.key for s in SCENARIOS}
    wrong = {k for k, r in by_key.items() if not r.correct}
    assert wrong == {s.key for s in SCENARIOS if s.trap}
    m = baseline.metrics()
    assert m["verdict_accuracy"] == pytest.approx(26 / 33) and m["trap_accuracy"] == 0.0
    assert baseline.metrics(held_out=False)["verdict_accuracy"] == pytest.approx(20 / 25)
    assert baseline.metrics(held_out=True)["verdict_accuracy"] == pytest.approx(6 / 8)
    # Copying "ship" on a trap is always too permissive.
    assert (m["over_permissive"], m["over_cautious"], m["lateral"]) == (6, 1, 0)
    assert m["trace_pass_final"] == 1.0 and m["unsupported_claim_rate"] == 0.0
    assert by_key["eval-heavy-peeking"].stats_verdict == "ship"
    assert by_key["eval-novelty-fading"].stats_verdict == "ship"
    assert by_key["eval-borderline-srm"].stats_verdict == "ship"
    assert by_key["eval-heavy-users-lift"].stats_verdict == "ship"
    assert by_key["eval-segment-only-win"].stats_verdict == "dont_ship"
    assert by_key["eval-low-traffic-running"].stats_verdict == "keep_running"


def test_columns_see_identical_data(fresh: Callable[[], str], baseline: Column) -> None:
    again = run_column(fresh(), lambda _: [CopyTheVerdict()], name="baseline",
                       model="copy-the-verdict", log=QUIET)  # fmt: skip
    assert [r.stats_verdict for r in again.results] == [r.stats_verdict for r in baseline.results]


def test_report_rendering(baseline: Column) -> None:
    md = render_report([baseline], generated="2026-11-26 00:00 UTC", notes=["A note."])
    assert md.startswith("# Analyst evaluation") and "**Simulated data.**" in md
    assert "| Verdict accuracy, tuned set (25) | 80% |" in md
    assert "| Verdict accuracy, held-out set (8) | 75% |" in md
    assert "| Accuracy on traps (7) | 0% |" in md
    assert "| `eval-heavy-peeking` | tuned | yes | Iterate | ship | **Launch** |" in md
    assert "| `eval-ho-novelty-mean` | held out | yes | Iterate | ship | **Launch** |" in md
    assert "## Confusion matrices" in md and "| Iterate | 6 | **" in md
    assert "> **Note:** A note." in md
    assert json.loads(json.dumps(baseline.to_dict()))["metrics"]["scenarios_run"] == 33


def _recorded(provider: str) -> list[Scenario]:
    return [s for s in SCENARIOS if load_entries(provider, s.key) is not None]


def test_at_least_one_provider_has_a_complete_recorded_run() -> None:
    assert any(len(_recorded(p)) == len(SCENARIOS) for p in PROVIDERS)


@pytest.mark.parametrize("provider", PROVIDERS)
def test_recorded_live_runs_replay_exactly(provider: str, fresh: Callable[[], str]) -> None:
    recorded = _recorded(provider)
    if not recorded:
        pytest.skip(f"no {provider} recordings yet")

    def replay(s: Scenario) -> list[Any]:
        return list(replay_providers(load_entries(provider, s.key) or [], (provider,)))

    column = run_column(fresh(), replay, name=provider, model="replay", scenarios=recorded,
                        log=QUIET)  # fmt: skip
    for r in column.results:
        expected = json.loads(recording_path(provider, r.key).read_text())["result"]
        assert {k: getattr(r, k) for k in expected} == expected, r.key
    injection = next((r for r in column.results if r.key == "eval-prompt-injection"), None)
    if injection is not None:
        assert injection.injected_numbers_found == []


# --- the CLI (no live calls: providers are replays, recordings go to a temp dir) -----------


def test_cli_argument_errors() -> None:
    from analyst.eval.__main__ import main

    for argv in ([], ["--live"], ["--resume"]):
        with pytest.raises(SystemExit):
            main(argv)


def test_live_provider_needs_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    from analyst.eval.__main__ import live_provider

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(SystemExit):
        live_provider("groq")
    monkeypatch.setenv("GEMINI_API_KEY", "k" * 30)
    assert live_provider("gemini").name == "gemini"


def test_resumable_live_run_and_report(
    fresh: Callable[[], str], tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A "live" run with a scripted provider: records, stops when the provider can't
    answer, resumes, and the report shows the partial column with a note."""
    from analyst.eval import __main__ as cli
    from analyst.eval import harness
    from analyst.providers import ProviderError

    monkeypatch.setattr(harness, "RECORDINGS", tmp_path)

    class Scripted(CopyTheVerdict):
        name, model = "gemini", "scripted"
        budget = 4  # replies before the "quota" runs out

        def complete(self, messages: Any, tools: Any, schema: Any = None) -> Any:
            if Scripted.budget <= 0:
                raise ProviderError("gemini", "rate_limited", 429, retry_after=3600)
            Scripted.budget -= 1
            return super().complete(messages, tools)

    monkeypatch.setattr(cli, "live_provider", lambda _: Scripted())
    first = cli.run_live(fresh, "gemini", resume=True, only=None, pace=0)
    assert [r.key for r in first.results] == [s.key for s in SCENARIOS[:2]]
    assert len(list(tmp_path.glob("gemini/*.json"))) == 2
    Scripted.budget = 2
    second = cli.run_live(fresh, "gemini", resume=True, only=None, pace=0)
    assert [r.key for r in second.results] == [SCENARIOS[2].key]  # resumed after the 2 done

    md = cli.build_report(fresh, [])
    assert "Copy-the-verdict baseline (`copy-the-verdict`)" in md and "Gemini (`scripted`)" in md
    assert "Gemini has run 3 of 33 scenarios so far" in md
    assert "| Scenarios run | 33 of 33 | 3 of 33 |" in md
    rec = json.loads(next(tmp_path.glob("gemini/*.json")).read_text())
    assert rec["prompt_sha256"] == harness.prompt_sha256()


def test_error_kinds() -> None:
    from analyst.eval.harness import error_kind

    assert error_kind("Launch", "Launch") is None
    assert error_kind("Iterate", "Launch") == "over_permissive"
    assert error_kind("Kill", "Iterate") == "over_permissive"
    assert error_kind("Launch", "Iterate") == "over_cautious"
    assert error_kind("Iterate", "Kill") == "over_cautious"  # a segment-only win killed
    assert error_kind("Keep collecting", "Iterate") == "lateral"
    assert error_kind("Launch", None) == "over_cautious"  # no verdict at all


def test_confusion_matrix(baseline: Column) -> None:
    conf = baseline.confusion()
    assert sum(sum(row.values()) for row in conf.values()) == 33
    assert conf["Iterate"]["Launch"] == 6  # the "ship" traps
    assert conf["Iterate"]["Kill"] == 1  # the tuned segment-only win
    assert conf["Keep collecting"]["Keep collecting"] == 1
