"""The analyst's output format: strict JSON, every statement citing tool outputs (D-032).

The model must answer with exactly one JSON object matching `AnalysisOutput` (results
analysis, Conclude) or `CritiqueOutput` (pre-launch design critique). Length caps keep the
decision memo to about one page.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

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


# --- JSON Schema for providers' native structured output (D-041) --------------------------

# Structure only. Length and count limits are left out: Gemini rejects schemas whose
# nested limits make constrained decoding too large ("too many states"), and the pydantic
# models enforce those limits on every answer anyway.
_KEEP = {"type", "properties", "required", "items", "enum", "additionalProperties"}


def _inline(node: Any, defs: dict[str, Any]) -> Any:
    if isinstance(node, dict):
        if "$ref" in node:
            return _inline(defs[node["$ref"].split("/")[-1]], defs)
        if "const" in node:  # a Literal with a single value
            return {"type": "string", "enum": [node["const"]]}
        out: dict[str, Any] = {}
        for k, v in node.items():
            if k == "properties":  # keys here are field names, not keywords
                out[k] = {name: _inline(sub, defs) for name, sub in v.items()}
            elif k in _KEEP:
                out[k] = _inline(v, defs)
        if "evidence" in out.get("properties", {}):  # every statement must cite something
            out["required"] = [*out.get("required", []), "evidence"]
        return out
    if isinstance(node, list):
        return [_inline(v, defs) for v in node]
    return node


def response_schema(job: str) -> dict[str, Any]:
    """The answer format as a self-contained JSON Schema (no $ref), derived from the same
    pydantic models that validate the answer, so the two can't drift."""
    model = AnalysisOutput if job == "analysis" else CritiqueOutput
    raw = model.model_json_schema()
    return _inline(raw, raw.get("$defs", {}))  # type: ignore[no-any-return]
