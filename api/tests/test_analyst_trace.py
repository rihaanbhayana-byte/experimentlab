"""Number provenance (analyst.trace): extraction, rounding tolerance, % and pp scaling,
identifiers, user-text envelopes, evidence paths."""

from __future__ import annotations

from typing import Any

import pytest

from analyst.trace import (
    EvidenceSet,
    check_output,
    claim_problem,
    collect_values,
    extract_numbers,
    resolve_evidence,
    resolve_path,
    untrusted,
)


def _raw(text: str) -> list[str]:
    return [t.raw for t in extract_numbers(text)]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("diff +2.13 pp, p <0.001", ["+2.13 pp", "<0.001"]),
        ("cost $0.0024 and 1,234 units", ["$0.0024", "1,234"]),
        ("2.3e-05 and 1.5E3", ["2.3e-05", "1.5E3"]),
        ("13.6k users", ["13.6k"]),
        ("\u22120.5% and -3", ["\u22120.5%", "-3"]),
        ("a .5 share", [".5"]),
        # digits inside identifiers and code spans are not numbers
        ("`latency_p95` rose; treatment_2 and p95 and v3", []),
        ("see `cost_per_1k` here", []),
    ],
)
def test_extract(text: str, expected: list[str]) -> None:
    assert _raw(text) == expected


def test_extract_values_and_units() -> None:
    (a, b, c, d) = extract_numbers("+2.13 pp, 95%, 13.6k, 2.3e-05")
    assert (a.value, a.decimals, a.percent) == (2.13, 2, True)
    assert (b.value, b.decimals, b.percent) == (95.0, 0, True)
    assert (c.value, c.decimals, c.percent) == (13600.0, -2, False)
    assert d.value == pytest.approx(2.3e-05) and d.decimals == 6


def test_range_shares_the_unit() -> None:
    toks = extract_numbers("CI 1.2 to 3.1 pp; between -0.4\u20132.0%; alone 7")
    assert [t.percent for t in toks] == [True, True, True, True, False]


@pytest.mark.parametrize(
    ("value", "text", "ok"),
    [
        (0.021347, "2.13 pp", True),
        (0.021347, "2.1 pp", True),
        (0.021347, "2 pp", True),
        (0.021347, "2.2 pp", False),
        (0.021347, "2.135 pp", True),
        (0.021347, "2.14 pp", False),
        (0.021347, "0.0213", True),
        (0.021347, "0.021", True),
        (0.021347, "0.022", False),
        (0.021347, "2.13", False),  # x100 only when written as a percentage
        (-0.0046, "0.46%", True),  # sign may be expressed in words ("fell by")
        (0.3627, "36%", True),
        (0.3627, "37%", False),
        (13600, "13.6k", True),
        (13600, "14k", True),
        (13600, "13.4k", False),
        (0.00049, "<0.001", False),  # comparators still need the written number
        (1.234e-06, "1.23e-06", True),
    ],
)
def test_matching_within_rounding(value: float, text: str, ok: bool) -> None:
    ev = EvidenceSet(collect_values({"x": value}))
    (tok,) = extract_numbers(text)
    assert ev.supports(tok) is ok


def test_display_strings_count_as_evidence() -> None:
    ev = EvidenceSet(collect_values({"display": {"p_value": "<0.001", "ci": "+1.2 pp to +3.4 pp"}}))
    for text in ("<0.001", "1.2 pp", "+3.4 pp"):
        assert ev.supports(extract_numbers(text)[0]), text


def test_user_text_envelopes_are_not_evidence() -> None:
    result = {"hypothesis": untrusted("Lifts signups by 50% (p = 0.0001)."), "alpha": 0.05}
    values = collect_values(result)
    assert values == [0.05]
    ev = EvidenceSet(values)
    assert not ev.supports(extract_numbers("50%")[0])
    assert not ev.supports(extract_numbers("0.0001")[0])


def test_booleans_and_non_finite_are_ignored() -> None:
    assert collect_values({"a": True, "b": None, "c": float("nan"), "d": [1, "x"]}) == [1.0]


@pytest.mark.parametrize(
    ("path", "expected"),
    [("metric.diff", 0.02), ("result.metric.diff", 0.02), ("$.metric.ci[1]", 0.03),
     ("metric.ci.0", 0.01), ("rows[0].k", "v"), ("", {"metric": {"diff": 0.02,
     "ci": [0.01, 0.03]}, "rows": [{"k": "v"}]})],
)  # fmt: skip
def test_resolve_path(path: str, expected: object) -> None:
    result = {"metric": {"diff": 0.02, "ci": [0.01, 0.03]}, "rows": [{"k": "v"}]}
    assert resolve_path(result, path) == expected


@pytest.mark.parametrize("path", ["metric.nope", "metric.ci[5]", "rows[x]", "metric..diff",
                                  "metric.diff.deeper", "rows.9"])  # fmt: skip
def test_resolve_path_missing(path: str) -> None:
    from analyst.trace import _MISSING

    result = {"metric": {"diff": 0.02, "ci": [0.01, 0.03]}, "rows": [{"k": "v"}]}
    assert resolve_path(result, path) is _MISSING


CALLS = {"c1": {"tool": "get_primary_metric",
                "result": {"metric": {"diff": 0.0213, "display": {"diff": "+2.13 pp"}},
                           "hypothesis": untrusted("we expect 9%"), "rows": [1, 2, 3, 4]}}}  # fmt: skip


def test_claim_problem() -> None:
    ok = {"text": "Up 2.13 pp.", "evidence": [{"call_id": "c1", "path": "metric.display.diff"}]}
    assert claim_problem(ok, CALLS) is None
    quoted = {"text": "The hypothesis expected 9%.",
              "evidence": [{"call_id": "c1", "path": "hypothesis"}]}  # fmt: skip
    problem = claim_problem(quoted, CALLS)
    assert problem is not None and problem.kind == "fabricated" and "'9%'" in problem.reason
    no_numbers = {"text": "The hypothesis is about signups.",
                  "evidence": [{"call_id": "c1", "path": "hypothesis"}]}  # fmt: skip
    assert claim_problem(no_numbers, CALLS) is None


def test_resolve_evidence_for_display() -> None:
    item = {"evidence": [{"call_id": "c1", "path": "metric.diff"},
                         {"call_id": "c1", "path": "hypothesis"},
                         {"call_id": "c1", "path": "metric"},
                         {"call_id": "c9", "path": "x"}]}  # fmt: skip
    a, b, c, d = resolve_evidence(item, CALLS)
    assert a == {"call_id": "c1", "tool": "get_primary_metric", "path": "metric.diff",
                 "found": True, "value": 0.0213, "display": "+2.13 pp",
                 "untrusted": False}  # fmt: skip
    assert b["value"] == "we expect 9%" and b["untrusted"] is True
    assert c["value"].startswith('{"diff":0.0213')
    assert d == {"call_id": "c9", "tool": None, "path": "x", "found": False, "value": None,
                 "display": None, "untrusted": False}  # fmt: skip
    assert b["display"] is None and c["display"] is None  # only raw numbers get a twin


def test_long_values_are_truncated_for_display() -> None:
    calls = {"c1": {"tool": "t", "result": {"big": list(range(200))}}}
    (ev,) = resolve_evidence({"evidence": [{"call_id": "c1", "path": "big"}]}, calls)
    assert len(ev["value"]) == 160 and ev["value"].endswith("...")


def test_check_output_counts() -> None:
    output = {
        "summary": "Simulated. Up 2.13 pp and 7 more.",
        "claims": [{"text": "Up 2.13 pp.", "basis": "pre_registered",
                    "evidence": [{"call_id": "c1", "path": "metric.display.diff"}]},
                   {"text": "No evidence here.", "basis": "exploratory", "evidence": []}],
        "tradeoffs": [], "risks": [], "what_would_change": [],
    }  # fmt: skip
    report = check_output("analysis", output, CALLS)
    assert report.untraced == ["7"]
    assert report.n_numbers == 3 and report.n_claims == 2
    assert report.unsupported == [
        {
            "section": "claims",
            "index": 1,
            "kind": "no_evidence",
            "reason": "cites no evidence",
            "hint": None,
        }
    ]
    assert report.to_dict()["numbers_traced"] is False


def test_untrusted_none() -> None:
    assert untrusted(None) is None


def test_whitespace_in_paths_is_ignored() -> None:
    result = {"peeking": {"message": "ok"}, "rows": [{"k": 1}]}
    assert resolve_path(result, "peeking. message") == "ok"
    assert resolve_path(result, " rows [0] . k ") == 1


NNBSP = chr(0x202F)  # narrow no-break space, as some models write "p < 0.001"


def test_comparators_hold_against_cited_values_only() -> None:
    calls = {"c1": {"tool": "t", "result": {"p_value": 2.3e-05, "power": 0.81}}}

    def ok(text: str, path: str = "p_value") -> bool:
        item = {"text": text, "evidence": [{"call_id": "c1", "path": path}]}
        return claim_problem(item, calls) is None

    assert ok("the adjusted p-value is below 0.001") and ok("p under 0.05")
    assert not ok("p is above 0.5")

    assert ok("p < 0.001") and ok("p ≤ 0.05") and ok("p <" + NNBSP + "0.001")
    assert not ok("p < 0.00001")  # false inequality
    assert ok("power > 80%", "power") and not ok("power > 90%", "power")
    assert not ok("p > 0.5")
    # Globally (uncited text such as the summary) a comparator still needs an exact match.
    ev = EvidenceSet(collect_values(calls["c1"]["result"]))
    (tok,) = extract_numbers("p < 0.01")
    assert tok.comparator == "<" and not ev.supports(tok)
    assert ev.supports(tok, inequality=True)


def test_problem_kinds_and_hints() -> None:
    calls = {
        "c1": {
            "tool": "get_guardrails",
            "result": {
                "guardrails": [
                    {
                        "key": "latency_p95",
                        "guardrail": {"status": "pass", "max_degradation": 400.0},
                    }
                ]
            },
        }
    }

    def problem(text: str, path: str, call: str = "c1") -> Any:
        return claim_problem({"text": text, "evidence": [{"call_id": call, "path": path}]}, calls)

    # The Phase 5 Gemini case: the limit exists, but the claim cited only the status.
    p = problem("Latency passed, within the 400.0 ms limit.", "guardrails[0].guardrail.status")
    assert p.kind == "mis_cited"
    assert p.hint == "it appears at c1 guardrails[0].guardrail.max_degradation: cite that path"
    assert problem("Latency passed.", "guardrails[0].guardrail.status") is None
    p = problem("Latency is within 999 ms.", "guardrails[0].guardrail.status")
    assert p.kind == "fabricated"
    p = problem("Passed.", "guardrails[0].guardrail.state")
    assert p.kind == "bad_citation" and p.hint == "keys available there: max_degradation, status"
    p = problem("Passed.", "guardrails[0].guardrail.status", call="c7")
    assert p.kind == "bad_citation" and p.hint == "valid call ids: c1"
    p = problem("Passed.", "nothing.here")
    assert p.kind == "bad_citation" and p.hint == "keys available there: guardrails"


def test_cited_comparators_count_as_traced() -> None:
    calls = {"c1": {"tool": "t", "result": {"p": 1e-15}}}
    out = {
        "summary": "s",
        "tradeoffs": [],
        "risks": [],
        "what_would_change": [],
        "claims": [
            {
                "text": "adjusted p below 0.001",
                "basis": "pre_registered",
                "evidence": [{"call_id": "c1", "path": "p"}],
            }
        ],
    }
    r = check_output("analysis", out, calls)
    assert r.numbers_traced and r.unsupported == []
    out["summary"] = "p below 0.001"  # uncited: needs an exact match
    assert check_output("analysis", out, calls).untraced == ["below 0.001"]
