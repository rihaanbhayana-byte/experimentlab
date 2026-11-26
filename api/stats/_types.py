"""Shared result types for the stats engine."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

Status = Literal["pass", "warn", "fail", "insufficient_data"]


class Serializable:
    """Mixin giving frozen result dataclasses a plain-dict form for the API layer."""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)  # type: ignore[call-overload]


@dataclass(frozen=True)
class CheckResult(Serializable):
    """Outcome of one "Can I trust this?" diagnostic."""

    name: str
    status: Status
    message: str
    details: dict[str, Any] = field(default_factory=dict)
