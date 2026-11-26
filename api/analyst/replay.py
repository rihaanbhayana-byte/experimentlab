"""Recorded provider replies, so tests and the CI eval never call a live model (D-035).

A recording is a JSON list of entries, in call order across every provider:

    {"provider": "groq", "model": "...", "text": "...", "tool_calls": [...]}
    {"provider": "groq", "error": "rate_limited", "status": 429}

`replay_providers(entries)` returns one `ReplayProvider` per provider name, all reading
from the same queue, so a recorded fallback (Groq fails, Gemini answers) replays exactly.
`RecordingProvider` wraps a live provider and appends what it sees.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from analyst.providers import Message, Provider, ProviderError, Reply, ToolCall, ToolSpec


class ReplayError(AssertionError):
    pass


def reply_to_entry(r: Reply) -> dict[str, Any]:
    return {
        "provider": r.provider,
        "model": r.model,
        "text": r.text,
        "tokens": r.tokens,
        "tool_calls": [
            {"id": c.id, "name": c.name, "arguments": c.arguments, "meta": c.meta}
            for c in r.tool_calls
        ],
    }


def entry_to_reply(e: dict[str, Any]) -> Reply:
    return Reply(
        provider=e["provider"],
        model=e.get("model", "replay"),
        text=e.get("text"),
        tool_calls=tuple(
            ToolCall(c["id"], c["name"], dict(c.get("arguments") or {}), dict(c.get("meta") or {}))
            for c in e.get("tool_calls", [])
        ),
        tokens=e.get("tokens"),
    )


class _Queue:
    def __init__(self, entries: Sequence[dict[str, Any]]) -> None:
        self.entries = list(entries)
        self.pos = 0
        self.requests: list[tuple[str, list[Message]]] = []  # what each call was sent


class ReplayProvider:
    def __init__(self, name: str, model: str, queue: _Queue) -> None:
        self.name = name
        self.model = model
        self._queue = queue

    @property
    def requests(self) -> list[tuple[str, list[Message]]]:
        return self._queue.requests

    def complete(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        response_schema: dict[str, Any] | None = None,
    ) -> Reply:
        q = self._queue
        q.requests.append((self.name, list(messages)))
        if q.pos >= len(q.entries):
            raise ReplayError(f"recording has no reply #{q.pos + 1}")
        entry = q.entries[q.pos]
        if entry["provider"] != self.name:
            raise ReplayError(
                f"reply #{q.pos + 1} was recorded from {entry['provider']}, not {self.name}"
            )
        q.pos += 1
        if "error" in entry:
            raise ProviderError(self.name, entry["error"], entry.get("status"))
        return entry_to_reply(entry)


def replay_providers(
    entries: Sequence[dict[str, Any]], names: Sequence[str] = ("groq", "gemini")
) -> list[ReplayProvider]:
    queue = _Queue(entries)
    models = {e["provider"]: e.get("model", "replay") for e in entries if "model" in e}
    return [ReplayProvider(n, models.get(n, "replay"), queue) for n in names]


def load_recording(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text())
    return list(data["replies"])


class RecordingProvider:
    """Wraps a live provider and records every reply and error, in order."""

    def __init__(self, inner: Provider, log: list[dict[str, Any]]) -> None:
        self._inner = inner
        self._log = log
        self.name = inner.name
        self.model = inner.model

    def complete(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        response_schema: dict[str, Any] | None = None,
    ) -> Reply:
        try:
            reply = self._inner.complete(messages, tools, response_schema)
        except ProviderError as e:
            self._log.append({"provider": self.name, "error": e.kind, "status": e.status})
            raise
        self._log.append(reply_to_entry(reply))
        return reply
