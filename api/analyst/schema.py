"""The analyst's output format: strict JSON, every statement citing tool outputs (D-032).

The model must answer with exactly one JSON object matching `AnalysisOutput` (results
analysis, Conclude) or `CritiqueOutput` (pre-launch design critique). Length caps keep the
decision memo to about one page.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

AnalystVerdict = Literal["Launch", "Iterate", "Kill", "Keep collecting"]
Basis = Literal["pre_registered", "exploratory"]
Job = Literal["critique", "analysis"]

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Evidence(_Strict):
    call_id: Annotated[str, StringConstraints(max_length=20)]
    path: Annotated[str, StringConstraints(max_length=200)]


class Point(_Strict):
    """A cited statement (tradeoff, risk, what would change the decision)."""

    text: Text
    evidence: list[Evidence] = Field(default_factory=list, max_length=6)


class Claim(Point):
    """A claim about the result; `basis` separates pre-registered from exploratory."""

    basis: Basis


class AnalysisOutput(_Strict):
    verdict: AnalystVerdict
    summary: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1,
                                              max_length=700)]  # fmt: skip
    claims: list[Claim] = Field(min_length=1, max_length=8)
    tradeoffs: list[Point] = Field(default_factory=list, max_length=4)
    risks: list[Point] = Field(default_factory=list, max_length=5)
    what_would_change: list[Point] = Field(default_factory=list, max_length=4)


Severity = Literal["high", "medium", "low"]
Category = Literal["underpowered", "weak_metric", "gameable_metric", "missing_guardrail", "other"]


class Finding(Point):
    severity: Severity
    category: Category


class CritiqueOutput(_Strict):
    summary: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1,
                                              max_length=700)]  # fmt: skip
    findings: list[Finding] = Field(default_factory=list, max_length=8)


# Sections whose items are cited statements, per job.
SECTIONS: dict[str, tuple[str, ...]] = {
    "analysis": ("claims", "tradeoffs", "risks", "what_would_change"),
    "critique": ("findings",),
}
