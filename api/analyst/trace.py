"""Number provenance: every number the analyst writes must come from a tool output (D-032).

This is the code-level enforcement of CLAUDE.md rule 2. Pure functions, no I/O.

* `extract_numbers` finds numeric tokens in prose. Digits inside identifiers
  (`latency_p95`, `treatment_2`) and inside `backticks` are not numbers.
* A token matches a tool value v when it is within half a unit of its last written digit
  of |v|, or of 100·|v| when it is written as a percentage or percentage points. So
  "2.1 pp" matches a diff of 0.02134 and "36%" matches 0.3627, but "2.3 pp" does not.
* Evidence is every numeric leaf of every tool output in the run, plus the numbers written
  in tool-generated strings (display strings such as "<0.001", check messages). Text the
  user wrote reaches the model only inside {"untrusted_user_text": ...} envelopes, and
  numbers inside an envelope never count as evidence, so a hypothesis that says
  "p = 0.0001" can't launder that number into the analysis.
* A cited claim is supported when it cites at least one evidence path, every path
  resolves, and every number in the claim is found in the values it cites.
"""

from __future__ import annotations

import bisect
import json
import math
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import asdict, dataclass, field
from typing import Any

from analyst.schema import SECTIONS

UNTRUSTED_KEY = "untrusted_user_text"


def untrusted(text: str | None) -> dict[str, str] | None:
    """Wrap user-written text so the model (and the trace) treat it as data."""
    return None if text is None else {UNTRUSTED_KEY: text}


@dataclass(frozen=True)
class NumberToken:
    raw: str
    value: float  # magnitude as written (sign dropped), percent not divided
    decimals: int  # decimal places as written (negative for "13k" style)
    percent: bool  # written with %, pp or "percentage points"
    comparator: str | None = None  # "<" or ">" (also ≤ ≥), for "p < 0.001"

    @property
    def tolerance(self) -> float:
        return 0.5 * 10.0 ** (-self.decimals) * (1 + 1e-9) + 1e-12


_BACKTICKS = re.compile(r"`[^`]*`")
_MINUS = "\u2212"  # Unicode minus sign, as models sometimes write it
_NUMBER = re.compile(
    r"""
    (?<![\w.])                                  # not part of an identifier or number
    (?P<cmp>(?:[<>≤≥~≈]|\b(?:below|under|less\s+than|above|over|more\s+than|greater\s+than)\s)\s?)?
    (?P<sign>[+\-\u2212])?
    \$?
    (?:
        (?P<int>\d{1,3}(?:,\d{3})+|\d+)(?P<frac>\.\d+)?
      | (?P<bare>\.\d+)
    )
    (?:[eE](?P<exp>[+\-\u2212]?\d+))?
    (?P<unit>\s?(?:%|pp\b|percentage\s+points?\b|k\b))?
    """,
    re.VERBOSE,
)


_COMPARATORS = {
    "<": "<", "≤": "<", "below": "<", "under": "<", "less than": "<",
    ">": ">", "≥": ">", "above": ">", "over": ">", "more than": ">", "greater than": ">",
}  # fmt: skip
_RANGE_JOIN = re.compile(r"^\s*(?:to|and|or|-|\u2013|\u2014|,)\s*$")


def extract_numbers(text: str) -> list[NumberToken]:
    """Numeric tokens in prose. In a range such as "1.2 to 3.1 pp" the unit applies to
    both ends."""
    text = _BACKTICKS.sub(" ", text)
    out: list[NumberToken] = []
    spans: list[tuple[int, int]] = []
    for m in _NUMBER.finditer(text):
        whole = (m.group("int") or "0").replace(",", "")
        frac = m.group("frac") or m.group("bare") or ""
        exp = int((m.group("exp") or "0").replace(_MINUS, "-"))
        unit = (m.group("unit") or "").strip()
        value = float(whole + frac) * 10.0**exp
        decimals = max(len(frac) - 1, 0) - exp
        if unit == "k":
            value *= 1000.0
            decimals -= 3
        if not math.isfinite(value):
            continue
        cmp = re.sub(r"\s+", " ", (m.group("cmp") or "").strip().lower())
        comparator = _COMPARATORS.get(cmp)
        out.append(NumberToken(m.group(0).strip(), value, decimals, unit not in ("", "k"),
                               comparator))  # fmt: skip
        spans.append(m.span())
    for i in range(len(out) - 2, -1, -1):
        nxt = out[i + 1]
        if (
            nxt.percent
            and not out[i].percent
            and _RANGE_JOIN.match(text[spans[i][1] : spans[i + 1][0]])
        ):
            t = out[i]
            out[i] = NumberToken(t.raw, t.value, t.decimals, True, t.comparator)
    return out


def collect_values(obj: Any) -> list[float]:
    """Magnitudes of every number in a tool output, skipping user-text envelopes."""
    out: list[float] = []

    def walk(x: Any) -> None:
        if isinstance(x, bool) or x is None:
            return
        if isinstance(x, int | float):
            if math.isfinite(x):
                out.append(abs(float(x)))
        elif isinstance(x, str):
            out.extend(t.value for t in extract_numbers(x))
        elif isinstance(x, Mapping):
            if UNTRUSTED_KEY in x:
                return
            for v in x.values():
                walk(v)
        elif isinstance(x, list | tuple):
            for v in x:
                walk(v)

    walk(obj)
    return out


class EvidenceSet:
    def __init__(self, values: Iterable[float]) -> None:
        self._plain = sorted(set(values))
        self._pct = sorted({v * 100.0 for v in self._plain})

    def supports(self, token: NumberToken, inequality: bool = False) -> bool:
        """Exact match within rounding. With `inequality` (cited evidence only), "< x" is
        also supported by a value below x, and "> x" by a value above it."""
        if self._near(self._plain, token) or (token.percent and self._near(self._pct, token)):
            return True
        if not inequality or token.comparator is None:
            return False
        values = self._pct if token.percent else self._plain
        if token.comparator == "<":
            return bool(values) and values[0] < token.value
        return bool(values) and values[-1] > token.value

    @staticmethod
    def _near(values: list[float], token: NumberToken) -> bool:
        lo = token.value - token.tolerance
        i = bisect.bisect_left(values, lo)
        return i < len(values) and values[i] <= token.value + token.tolerance


# --- Evidence paths ----------------------------------------------------------------------

_PATH_PART = re.compile(r"([^.\[\]]+)|\[(\d+)\]")
_MISSING = object()


def resolve_path(result: Any, path: str) -> Any:
    """Follow `a.b[0].c` into a tool result. Returns _MISSING if it doesn't resolve."""
    # Models sometimes write "peeking. message": whitespace is never part of a key here.
    path = re.sub(r"\s+", "", path)
    for prefix in ("$.", "result."):
        if path.startswith(prefix):
            path = path[len(prefix) :]
    if path in ("", "$", "result"):
        return result
    node = result
    pos = 0
    for m in _PATH_PART.finditer(path):
        if m.start() != pos and path[pos : m.start()] != ".":
            return _MISSING
        pos = m.end()
        key, index = m.group(1), m.group(2)
        if index is not None:
            if not isinstance(node, list) or int(index) >= len(node):
                return _MISSING
            node = node[int(index)]
        elif isinstance(node, Mapping) and key in node:
            node = node[key]
        elif isinstance(node, list) and key.isdigit() and int(key) < len(node):
            node = node[int(key)]
        else:
            return _MISSING
    return node if pos == len(path) else _MISSING


def _display_value(node: Any) -> Any:
    if isinstance(node, Mapping) and UNTRUSTED_KEY in node:
        return node[UNTRUSTED_KEY][:160]
    if node is None or isinstance(node, bool | int | float | str):
        return node
    text = json.dumps(node, separators=(",", ":"), default=str)
    return text if len(text) <= 160 else text[:157] + "..."


def _display_for(result: Any, path: str) -> str | None:
    """The Python-formatted twin of a raw cited number, if the tool output has one: for
    `a.b.diff` it's `a.b.display.diff`, for `progress` it's `progress_display`. Lets the
    dashboard show "+4.31 pp" with its unit instead of 0.0431."""
    head, _, last = path.rpartition(".")
    for candidate in (f"{head}.display.{last}" if head else f"display.{last}",
                      f"{path}_display"):  # fmt: skip
        node = resolve_path(result, candidate)
        if isinstance(node, str):
            return node
    return None


def resolve_evidence(
    item: Mapping[str, Any], calls: Mapping[str, Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """The cited values, for display: [{call_id, tool, path, value, display, untrusted}]."""
    out = []
    for ev in item.get("evidence", []):
        call = calls.get(ev["call_id"])
        node = _MISSING if call is None else resolve_path(call["result"], ev["path"])
        display = (
            _display_for(call["result"], ev["path"])
            if call is not None and isinstance(node, int | float) and not isinstance(node, bool)
            else None
        )
        out.append({
            "call_id": ev["call_id"],
            "tool": call["tool"] if call else None,
            "path": ev["path"],
            "found": node is not _MISSING,
            "value": None if node is _MISSING else _display_value(node),
            "display": display,
            "untrusted": isinstance(node, Mapping) and UNTRUSTED_KEY in node,
        })  # fmt: skip
    return out


# --- Checking an output ------------------------------------------------------------------


@dataclass
class TraceReport:
    numbers_traced: bool
    untraced: list[str] = field(default_factory=list)
    unsupported: list[dict[str, Any]] = field(default_factory=list)
    n_numbers: int = 0
    n_claims: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _texts(job: str, output: Mapping[str, Any]) -> Iterator[str]:
    yield str(output.get("summary", ""))
    for section in SECTIONS[job]:
        for item in output.get(section, []):
            yield str(item.get("text", ""))


def _numeric_leaves(obj: Any, prefix: str = "") -> Iterator[tuple[str, float]]:
    """(path, magnitude) for every number in a tool result, skipping user-text envelopes;
    numbers inside tool-written strings are reported at the string's path."""
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, int | float):
        if math.isfinite(obj):
            yield prefix, abs(float(obj))
    elif isinstance(obj, str):
        for t in extract_numbers(obj):
            yield prefix, t.value
    elif isinstance(obj, Mapping):
        if UNTRUSTED_KEY in obj:
            return
        for k, v in obj.items():
            yield from _numeric_leaves(v, f"{prefix}.{k}" if prefix else str(k))
    elif isinstance(obj, list | tuple):
        for i, v in enumerate(obj):
            yield from _numeric_leaves(v, f"{prefix}[{i}]")


def locate(token: NumberToken, calls: Mapping[str, Mapping[str, Any]], limit: int = 3
           ) -> list[str]:  # fmt: skip
    """Where a number does appear in this run's tool outputs: ["c4 guardrails[1]...", ...]."""
    out = []
    for call_id, call in calls.items():
        for path, value in _numeric_leaves(call["result"]):
            if EvidenceSet([value]).supports(token):
                out.append(f"{call_id} {path}")
                if len(out) >= limit:
                    return out
    return out


@dataclass(frozen=True)
class ClaimProblem:
    """Why a cited statement is unsupported.

    kind: "no_evidence" (cites nothing), "bad_citation" (unknown call or a path that
    doesn't resolve), "mis_cited" (a number exists in this run's tool outputs, but not in
    what the statement cites) or "fabricated" (the number exists in no tool output).
    """

    kind: str
    reason: str
    hint: str | None = None  # for the regeneration feedback


def _keys_at(result: Any, path: str) -> list[str]:
    """Keys available at the deepest part of `path` that resolves, for feedback."""
    parts = [p for p in re.split(r"\.(?![^\[]*\])", re.sub(r"\s+", "", path)) if p]
    node: Any = result
    for i in range(len(parts), -1, -1):
        prefix = ".".join(parts[:i])
        node = resolve_path(result, prefix) if prefix else result
        if node is not _MISSING:
            break
    if isinstance(node, Mapping):
        return sorted(str(k) for k in node)[:12]
    if isinstance(node, list):
        return [f"[0]..[{len(node) - 1}]"] if node else []
    return []


def claim_problem(
    item: Mapping[str, Any], calls: Mapping[str, Mapping[str, Any]]
) -> ClaimProblem | None:
    """Why a cited statement is unsupported, or None if it is supported."""
    evidence = item.get("evidence", [])
    if not evidence:
        return ClaimProblem("no_evidence", "cites no evidence")
    nodes = []
    for ev in evidence:
        call = calls.get(ev["call_id"])
        if call is None:
            return ClaimProblem("bad_citation", f"cites unknown call {ev['call_id']!r}",
                                f"valid call ids: {', '.join(calls) or 'none'}")  # fmt: skip
        node = resolve_path(call["result"], ev["path"])
        if node is _MISSING:
            keys = _keys_at(call["result"], ev["path"])
            return ClaimProblem(
                "bad_citation",
                f"path {ev['path']!r} not found in {ev['call_id']} ({call['tool']})",
                f"keys available there: {', '.join(keys)}" if keys else None,
            )
        nodes.append(node)
    cited = EvidenceSet(collect_values(nodes))
    for tok in extract_numbers(str(item.get("text", ""))):
        if not cited.supports(tok, inequality=True):
            where = locate(tok, calls)
            if where:
                return ClaimProblem(
                    "mis_cited",
                    f"number {tok.raw!r} is not in the evidence it cites",
                    f"it appears at {'; '.join(where)}: cite that path",
                )
            return ClaimProblem(
                "fabricated",
                f"number {tok.raw!r} appears in no tool output",
                "remove it, or say the number is not available",
            )
    return None


def check_output(
    job: str, output: Mapping[str, Any], calls: Mapping[str, Mapping[str, Any]]
) -> TraceReport:
    """`calls` maps call_id -> {"tool": name, "result": tool output} for this run.

    Every number must match a tool output exactly (within rounding). The one exception:
    a comparator ("p < 0.001", "below 0.001") inside a cited statement counts as traced
    when the statement's citation check passes, i.e. the inequality holds for a value it
    cites. The summary cites nothing, so its numbers must match exactly.
    """
    evidence = EvidenceSet(collect_values([c["result"] for c in calls.values()]))
    untraced: list[str] = []
    unsupported: list[dict[str, Any]] = []
    n_numbers = n_claims = 0

    def trace(text: str, cited_ok: bool) -> None:
        nonlocal n_numbers
        for tok in extract_numbers(text):
            n_numbers += 1
            if not (evidence.supports(tok) or (cited_ok and tok.comparator is not None)):
                untraced.append(tok.raw)

    trace(str(output.get("summary", "")), cited_ok=False)
    for section in SECTIONS[job]:
        for i, item in enumerate(output.get(section, [])):
            n_claims += 1
            problem = claim_problem(item, calls)
            if problem:
                unsupported.append({"section": section, "index": i, "kind": problem.kind,
                                    "reason": problem.reason, "hint": problem.hint})  # fmt: skip
            trace(str(item.get("text", "")), cited_ok=problem is None)
    return TraceReport(not untraced, untraced, unsupported, n_numbers, n_claims)
