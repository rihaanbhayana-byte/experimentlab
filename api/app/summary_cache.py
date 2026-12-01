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

The cache lives in process memory and is also saved in Postgres (`summary_cache`,
migration 008, D-063): a cold start loads the saved summaries before serving, so the first
list page after the free host wakes is instant instead of recomputing every experiment
(about 15 s on 0.1 CPU). A saved summary is used only if its experiment's fingerprint and
the code revision (a hash of the API's source) both still match. It holds API outputs
only, never secrets.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from app.schemas import ExperimentSummary

log = logging.getLogger(__name__)

API_ROOT = Path(__file__).resolve().parent.parent
_CODE_DIRS = ("app", "analytics", "stats", "analyst", "simulator", "assignment")


def code_revision() -> str:
    """A hash of every Python source file results depend on: any code change (a deploy)
    invalidates saved summaries, so they can't outlive the code that computed them."""
    h = hashlib.sha256()
    for d in _CODE_DIRS:
        for f in sorted((API_ROOT / d).rglob("*.py")):
            h.update(str(f.relative_to(API_ROOT)).encode())
            h.update(f.read_bytes())
    return h.hexdigest()[:16]


def fingerprint_key(fp: tuple[Any, ...]) -> str:
    """A fingerprint as stable text (timestamps in ISO form), to compare and to store."""
    return json.dumps(list(fp), default=str, separators=(",", ":"))


@dataclass(frozen=True)
class Entry:
    fingerprint: str  # fingerprint_key(...)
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


Persist = Callable[[str, Entry], None]


class SummaryCache:
    def __init__(self, persist: Persist | None = None) -> None:
        self._persist = persist
        self._entries: dict[str, Entry] = {}
        self._lock = threading.Lock()
        # Single flight: one computation per key at a time; others wait and reuse it.
        self._key_locks: dict[str, threading.Lock] = {}
        self.hits = 0
        self.misses = 0

    def load(self, entries: Iterable[tuple[str, Entry]]) -> int:
        """Prefill from saved summaries (startup). Returns how many were loaded."""
        n = 0
        with self._lock:
            for key, entry in entries:
                self._entries[key] = entry
                n += 1
        return n

    def _get(self, key: str, fp: str) -> Entry | None:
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
        for key, raw in fingerprints:
            fp = fingerprint_key(raw)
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
                        if self._persist is not None:
                            try:
                                self._persist(key, entry)
                            except Exception:  # saving is an optimisation, never an error
                                log.warning("saving the summary for %s failed", key,
                                            exc_info=True)  # fmt: skip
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
