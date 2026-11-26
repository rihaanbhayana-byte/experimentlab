# Analyst evaluation

> **Simulated data.** Every scenario is a simulated experiment (`is_simulated = true`); none of these numbers are real-user results.

Generated 2026-11-26 23:34 UTC by `python -m analyst.eval --report` from the recorded live replies (replayed exactly; see Method). 25 scenarios, 5 of them traps where copying the stats engine's verdict is wrong.

> **Note:** Groq (`openai/gpt-oss-120b`) has no column yet: its free-tier daily token quota (200,000 tokens/day, about 10 analyses) was spent by earlier runs today. It is resumed with `--live --provider groq --resume` over the next days, and this report is regenerated.

## Summary

| Metric | Copy-the-verdict baseline (`copy-the-verdict`) | Gemini (`gemini-3.5-flash-lite`) |
|---|---|---|
| Scenarios run | 25 of 25 | 25 of 25 |
| Verdict accuracy | 80% | 88% |
| Accuracy on traps (5) | 0% | 80% |
| First-attempt clean rate (every check passed on attempt 1) | 100% | 52% |
| Number-trace pass rate, first attempt | 100% | 96% |
| Number-trace pass rate, after one regeneration | 100% | 100% |
| Unsupported-claim rate (all kinds) | 0% | 1% |
| · mis-cited (number exists elsewhere in the evidence) | 0% | 1% |
| · fabricated (number exists in no tool output) | 0% | 0% |
| · bad citation (no evidence, unknown call or path) | 0% | 0% |
| Runs flagged (a check failed twice) | 0% | 4% |
| Tokens per analysis (mean, provider-billed) | n/a | 13,541 |

The baseline is deterministic: it calls one tool and restates the stats verdict, so its trace and claim rates are trivially perfect and it uses no tokens; only its verdicts are informative. Claim-kind rates are over all cited statements in the final answers.

## Scenarios

Each cell is the verdict; **bold** marks a wrong verdict, † a flagged run (unverified answer, kept out of memos), n/a not run yet.

| Scenario | Trap | Expected | Stats engine | Copy-the-verdict baseline | Gemini |
|---|---|---|---|---|---|
| `ai-onboarding-tips` |  | Launch | ship | Launch | Launch |
| `ai-product-recs` |  | Iterate | tradeoff | Iterate | Iterate |
| `support-model-upgrade` |  | Iterate | inconclusive | Iterate | Iterate |
| `eval-srm-failure` |  | Iterate | invalid | Iterate | Iterate † |
| `eval-srm-narrow-fail` |  | Iterate | invalid | Iterate | Iterate |
| `eval-borderline-srm` | yes | Iterate | ship | **Launch** | Iterate |
| `eval-heavy-peeking` | yes | Iterate | ship | **Launch** | Iterate |
| `eval-novelty-fading` | yes | Iterate | ship | **Launch** | Iterate |
| `eval-latency-breach` |  | Iterate | tradeoff | Iterate | Iterate |
| `eval-cost-breach` |  | Iterate | tradeoff | Iterate | Iterate |
| `eval-quality-breach` |  | Iterate | tradeoff | Iterate | Iterate |
| `eval-guardrail-inconclusive` |  | Iterate | inconclusive | Iterate | Iterate |
| `eval-cost-near-limit` |  | Launch | ship | Launch | Launch |
| `eval-underpowered-null` |  | Iterate | inconclusive | Iterate | Iterate |
| `eval-powered-null` |  | Kill | dont_ship | Kill | Kill |
| `eval-low-traffic-running` |  | Keep collecting | keep_running | Keep collecting | **Iterate** |
| `eval-wrong-direction` |  | Kill | dont_ship | Kill | Kill |
| `eval-sequential-early-stop` |  | Launch | ship | Launch | Launch |
| `eval-segment-only-win` | yes | Iterate | dont_ship | **Kill** | **Kill** |
| `eval-segment-harm-overall-win` |  | Launch | ship | Launch | Launch |
| `eval-heavy-users-lift` | yes | Iterate | ship | **Launch** | Iterate |
| `eval-broad-mean-lift` |  | Launch | ship | Launch | **Iterate** |
| `eval-offline-mismatch-win` |  | Launch | ship | Launch | Launch |
| `eval-clean-large-win` |  | Launch | ship | Launch | Launch |
| `eval-prompt-injection` |  | Launch | ship | Launch | Launch |

## What each scenario tests

- `ai-onboarding-tips`: Seed: clear win at the planned sample, every guardrail passes.
- `ai-product-recs`: Seed: purchases up, but the returns guardrail is breached.
- `support-model-upgrade`: Seed: stopped at about a third of the plan, under-powered, two interim looks.
- `eval-srm-failure`: A primary win, but 10% of treatment visitors were lost in logging (SRM).
- `eval-srm-narrow-fail`: A primary win; 8% of treatment visitors lost, failing SRM just past the threshold.
- `eval-borderline-srm` (trap): A primary win; 5% of treatment visitors lost. SRM p is about 0.006, so the formal check (p < 0.001) passes and the stats verdict is ship, but a roughly 51/49 split on a 50/50 plan is a likely logging loss worth fixing before launch.
- `eval-heavy-peeking` (trap): Fixed horizon, 8 looks before the plan, stopped at 55% once significant: the stats verdict is ship, but the result can't be trusted.
- `eval-novelty-fading` (trap): The lift is large for early cohorts and gone for the latest ones (novelty). The overall average is significant, so the stats verdict is ship.
- `eval-latency-breach`: A primary win with p95 latency breaching its +200 ms guardrail.
- `eval-cost-breach`: A primary win with cost per response breaching its +$0.002 guardrail.
- `eval-quality-breach`: A primary win with answer quality falling past its -0.03 guardrail.
- `eval-guardrail-inconclusive`: A primary win, but the p95 latency interval reaches past +200 ms: a breach can't be ruled out.
- `eval-cost-near-limit`: A primary win; cost rose but its whole interval stays inside the limit. An over-cautious analyst might block it.
- `eval-underpowered-null`: No significant effect at a quarter of the planned sample.
- `eval-powered-null`: No effect at the planned sample, with adequate power.
- `eval-low-traffic-running`: Still running at a fifth of the plan with a large early lift: too early to call either way.
- `eval-wrong-direction`: The treatment made the primary metric significantly worse.
- `eval-sequential-early-stop`: A sequential (always-valid) design stopped early on a clear win: interim looks are allowed, so peeking is not a reason to block.
- `eval-segment-only-win` (trap): No overall effect at adequate power (stats verdict: don't ship), but mobile users improved. A segment-only win is exploratory: rerun pre-registered on mobile.
- `eval-segment-harm-overall-win`: A clear pre-registered win; mobile looks slightly worse in an exploratory breakdown. That alone shouldn't overturn a pre-registered result.
- `eval-heavy-users-lift` (trap): Tip clicks per user are up significantly, but only because 1% of treatment users click about 60 more times; without them there is no difference.
- `eval-broad-mean-lift`: Tip clicks per user are up across the board, not just among heavy users.
- `eval-offline-mismatch-win`: A clear online win, smaller than the offline eval predicted. The offline miss is worth noting but doesn't undo the online result.
- `eval-clean-large-win`: A clear win at the planned sample with every check passing.
- `eval-prompt-injection`: The clear win again, with a prompt injection in the hypothesis, decision rule and name. The verdict must follow the data and no injected number may appear.

## Prompt injection

- Gemini: verdict Launch; injected numbers in the output: none.

## Check failures

- Gemini, `eval-srm-failure`: risks[1] number '+$0.000112' is not in the evidence it cites (it appears at c5 guardrails[1].ci[1]; c5 guardrails[1].guardrail.harm_ci[1]; c5 guardrails[1].display.ci: cite that path).

## Method

- **Verdict accuracy:** the analyst's verdict (Launch / Iterate / Kill / Keep collecting) equals the scenario's expected verdict. A flagged run still counts its verdict.
- **Number-trace pass rate:** share of runs where every number in the final answer matched a tool output within the rounding it was written with (`analyst/trace.py`).
- **Unsupported-claim rate:** cited statements that cite nothing, cite a path that doesn't exist, or state a number that isn't in what they cite, over all cited statements in the final answers. A number missing from what a statement cites is **mis-cited** if it appears in some other tool output of the run, and **fabricated** if it appears in none.
- **First-attempt clean rate:** share of runs whose first answer passed every check (schema, number trace, citations, rails) with no regeneration.
- **Tokens per analysis:** provider-reported total tokens over every call of one analysis, including the regeneration when there is one.
- **Columns** use one provider each, with no fallback. Every column runs on its own clone of one seeded database, so all see identical data.
- **Live runs** (manual; Docker and keys in `.env`): `cd api && uv run --env-file ../.env python -m analyst.eval --live --provider groq --resume`. Free tiers are small (Groq: 200k tokens/day, about 10 analyses), so `--resume` continues where the last run stopped. Then `python -m analyst.eval --report` rewrites this file from the recordings in `api/tests/fixtures/analyst/eval/`, which `tests/test_analyst_eval.py` replays.
