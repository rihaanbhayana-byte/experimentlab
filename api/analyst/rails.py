"""Rules on the analyst's conclusions, enforced in code rather than the prompt (D-034).

* The skeptic can be more cautious than the stats engine, never less: "Launch" requires
  the mechanical verdict to be `ship`.
* A failed sample-ratio check makes every result untrustworthy: the verdict must be
  "Iterate" (fix assignment or logging and rerun).
* "Keep collecting" only makes sense while the experiment is still running.
* Simulated data must be called "Simulated" in the summary (CLAUDE.md rule 5).
* Segment breakdowns are exploratory: a statement citing `get_segments` must have
  basis "exploratory", so a Launch can never rest on a segment-only win (D-038). (A
  segment-only win also never has stats verdict `ship`, so the Launch rule blocks it.)
Pure function, no I/O.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

_SIMULATED = re.compile(r"\bsimulated\b", re.IGNORECASE)


def rail_failures(
    job: str,
    output: Mapping[str, Any],
    *,
    is_simulated: bool,
    stats_verdict: str | None,
    status: str,
    calls: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[str]:
    failures = []
    if is_simulated and not _SIMULATED.search(str(output.get("summary", ""))):
        failures.append('This experiment uses simulated data: the summary must say "Simulated".')
    if job != "analysis":
        return failures
    segment_calls = {k for k, c in (calls or {}).items() if c.get("tool") == "get_segments"}
    for i, claim in enumerate(output.get("claims", [])):
        cites = {e.get("call_id") for e in claim.get("evidence", [])}
        if claim.get("basis") == "pre_registered" and cites & segment_calls:
            failures.append(
                f"claims[{i}] cites a segment breakdown but is labelled pre_registered: "
                "segments are exploratory."
            )
    verdict = output.get("verdict")
    if verdict == "Launch" and stats_verdict != "ship":
        failures.append(
            f'"Launch" is not allowed: the stats engine\'s verdict is {stats_verdict!r}, not '
            "'ship'. The analyst may be more cautious than the stats engine, never less."
        )
    if stats_verdict == "invalid" and verdict != "Iterate":
        failures.append(
            'The sample ratio mismatch check failed, so the verdict must be "Iterate" (fix '
            "assignment or logging and rerun)."
        )
    if verdict == "Keep collecting" and status != "running":
        failures.append(
            f'"Keep collecting" is not possible: the experiment is {status}, not running.'
        )
    return failures
