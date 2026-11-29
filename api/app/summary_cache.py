"""In-process cache of list summaries (D-049).

Computing results costs 0.3 to 0.8 s per experiment (mostly the seeded bootstrap for
percentile metrics), so the list pages (`GET /experiments`, `GET /overview`) must not
recompute every experiment on every load. Each cached summary is stored with a fingerprint
of everything its results depend on (store.list_fingerprints); a changed fingerprint, such
as a new event, a new result view or a lifecycle change, recomputes that experiment only.

Results are a pure function of the database state except for one value: a running
experiment's `days_running` grows with the clock. Cache hits recompute it with the same
formula as `results.analyze` (end = stopped_at or now, start = first event or started_at),
so no cached number goes stale and no TTL is needed.

The cache lives in process memory (free tier: one small instance); a restart just
recomputes on first load. It holds API outputs only, never secrets.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.schemas import ExperimentSummary


@dataclass(frozen=True)
class Entry:
    fingerprint: tuple[Any, ...]
    summary: ExperimentSummary
    # Start of the data window (or started_at): the clock-dependent part of days_running.
    data_start: datetime | None


def days_running(entry: Entry, now: datetime) -> float | None:
    """Same formula as results.analyze; only running experiments change with the clock."""
    s = entry.summary
    if entry.data_start is None or s.days_running is None:
        return s.days_running
    end = s.stopped_at or now
    return max(0.0, (end - entry.data_start).total_seconds() / 86400)


class SummaryCache:
    def __init__(self) -> None:
        self._entries: dict[str, Entry] = {}
        self._lock = threading.Lock()
        # Single flight: one computation per key at a time; others wait and reuse it.
        self._key_locks: dict[str, threading.Lock] = {}
        self.hits = 0
        self.misses = 0

    def _get(self, key: str, fp: tuple[Any, ...]) -> Entry | None:
        with self._lock:
            entry = self._entries.get(key)
        return entry if entry is not None and entry.fingerprint == fp else None

    def _key_lock(self, key: str) -> threading.Lock:
        with self._lock:
            return self._key_locks.setdefault(key, threading.Lock())

    def summaries(
        self,
        fingerprints: Sequence[tuple[str, tuple[Any, ...]]],
        compute: Callable[[str], tuple[ExperimentSummary, datetime | None]],
        now: datetime,
        cacheable: Callable[[ExperimentSummary], bool] = lambda _: True,
    ) -> list[ExperimentSummary]:
        """Summaries in fingerprint order. `compute(key)` runs only for keys whose
        fingerprint changed (or that are new); `cacheable` keeps errors out of the cache."""
        out: list[ExperimentSummary] = []
        live = set()
        for key, fp in fingerprints:
            live.add(key)
            entry = self._get(key, fp)
            if entry is None:
                with self._key_lock(key):
                    entry = self._get(key, fp)  # computed while we waited?
                    if entry is None:
                        self.misses += 1
                        summary, start = compute(key)
                        if not cacheable(summary):
                            out.append(summary)
                            continue
                        entry = Entry(fp, summary, start)
                        with self._lock:
                            self._entries[key] = entry
                    else:
                        self.hits += 1
            else:
                self.hits += 1
            if entry.summary.status == "running":
                out.append(
                    entry.summary.model_copy(update={"days_running": days_running(entry, now)})
                )
            else:
                out.append(entry.summary)
        with self._lock:
            for gone in set(self._entries) - live:  # e.g. a deleted draft
                del self._entries[gone]
                self._key_locks.pop(gone, None)
        return out
