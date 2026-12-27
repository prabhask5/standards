"""Splitting, ordering and time limits from history (ARCHITECTURE.md § Splitting and time limits).

Pure functions over a `History`: each test's recent durations and failures. A repository never
tunes any of this; a test with no history is estimated from its suite.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

STARTUP_S = 30.0        # what a new runner costs before the first test
MIN_JOB_WORK_S = 90.0   # a job is not started for less work than this
TEST_FLOOR_S = 30.0     # no test's limit is shorter
JOB_FLOOR_S = 300.0     # no job's limit is shorter
DEFAULT_TEST_S = 1.0    # a test in a suite with no history at all


@dataclass
class TestHistory:
    durations: list[float] = field(default_factory=list)  # seconds, most recent last
    failed_recently: bool = False   # failed on this branch's last run
    flaky_recently: bool = False    # flaked in the last 14 days
    changed: bool = False           # its file changed in this change


def percentile(values: list[float], p: float) -> float:
    """The nearest-rank percentile (p in 0..100) of values; 0 for none."""
    if not values:
        return 0.0
    s = sorted(values)
    k = max(0, math.ceil(p / 100 * len(s)) - 1)
    return s[k]


def estimate(test: str, history: dict[str, TestHistory]) -> float:
    """A test's expected duration: its p90, or for a new test the median of the others' p90."""
    h = history.get(test)
    if h and h.durations:
        return percentile(h.durations, 90)
    known = [percentile(x.durations, 90) for x in history.values() if x.durations]
    return percentile(known, 50) if known else DEFAULT_TEST_S


def split(tests: list[str], history: dict[str, TestHistory], target_s: float, max_jobs: int) -> list[list[str]]:
    """Tests into jobs that each finish within target_s (startup included), fewest jobs first.

    Longest-processing-time first: tests are placed, longest first, into the job with the least
    work. The number of jobs is the least that fits the target, at most max_jobs, and never so
    many that a job has under MIN_JOB_WORK_S of work. Deterministic for the same input.
    """
    if not tests:
        return []
    cost = {t: estimate(t, history) for t in tests}
    total = sum(cost.values())
    room = max(target_s - STARTUP_S, 1.0)
    cap = max(1, min(max_jobs, len(tests), int(total // MIN_JOB_WORK_S)))
    jobs = min(cap, max(1, math.ceil(total / room)))
    while True:
        bins: list[list[str]] = [[] for _ in range(jobs)]
        load = [0.0] * jobs
        for t in sorted(tests, key=lambda t: (-cost[t], t)):
            i = min(range(jobs), key=lambda i: (load[i], i))
            bins[i].append(t)
            load[i] += cost[t]
        if max(load) <= room or jobs >= cap:
            return [order(b, history) for b in bins if b]
        jobs += 1


def order(tests: list[str], history: dict[str, TestHistory]) -> list[str]:
    """Most likely to fail first: failed last time, changed, recently flaky; then the rest by name."""
    def rank(t: str) -> tuple:
        h = history.get(t, TestHistory())
        return (not h.failed_recently, not h.changed, not h.flaky_recently, t)
    return sorted(tests, key=rank)


def test_limit(test: str, history: dict[str, TestHistory]) -> float:
    """Three times the test's p99, at least TEST_FLOOR_S."""
    h = history.get(test)
    p99 = percentile(h.durations, 99) if h and h.durations else estimate(test, history)
    return max(TEST_FLOOR_S, 3 * p99)


def job_limit(tests: list[str], history: dict[str, TestHistory]) -> float:
    """Twice the job's planned time, at least JOB_FLOOR_S."""
    return max(JOB_FLOOR_S, 2 * (STARTUP_S + sum(estimate(t, history) for t in tests)))


def unit_cost(unit: str, history: dict[str, TestHistory]) -> float:
    """What a unit of work takes: a test, or a file or package, as the sum of the tests in it."""
    if unit in history:
        return estimate(unit, history)
    inside = [estimate(t, history) for t in history if t.startswith(unit + "::")]
    return sum(inside) if inside else estimate(unit, {})


LINE = re.compile(r":\d+(?=@|$)")


def _inside(tests: dict[str, list[str]], history: dict[str, TestHistory]) -> dict[str, float]:
    """What units take that say which tests they have. A test whose name has its line goes by another name once
    something is written above it: then it takes what the middle one of its file did."""
    known: dict[str, list[float]] = {}
    for t, h in history.items():
        if h.durations:
            known.setdefault(LINE.sub("", t), []).append(percentile(h.durations, 90))
    new = estimate("", history)
    return {u: sum(estimate(t, history) if t in history and history[t].durations else percentile(known.get(LINE.sub("", t), [new]), 50) for t in all_)
            for u, all_ in tests.items()}


def into(units: list[str], history: dict[str, TestHistory], jobs: int, tests: dict[str, list[str]] | None = None) -> list[list[str]]:
    """Units into exactly `jobs` parts of about the same length, the longest placed first. Every job of
    a suite computes this by itself from the same list and history, and takes its own part. `tests` says what
    is in a unit, where its tests' names do not begin with its own."""
    parts: list[list[str]] = [[] for _ in range(jobs)]
    load = [0.0] * jobs
    cost = {u: unit_cost(u, history) for u in units} if tests is None else _inside(tests, history)
    for u in sorted(units, key=lambda u: (-cost[u], u)):
        i = min(range(jobs), key=lambda i: (load[i], i))
        parts[i].append(u)
        load[i] += cost[u]
    return [order(p, history) for p in parts]


def shards(history: dict[str, TestHistory], target_s: float, max_jobs: int, fixed_s: float = STARTUP_S, work: float = 0) -> int:
    """How many jobs a suite needs to end within the target. `work` is how long all of it kept machines busy
    lately, once they were prepared; before that is known, what its tests took. `fixed_s` is what every job costs
    before its first test. Never more than can end sooner for it: no part is shorter than the longest test."""
    each = [percentile(h.durations, 50) for h in history.values() if h.durations]
    total = work or sum(each)
    if not total or not each:
        return 1
    room = max(target_s - fixed_s, MIN_JOB_WORK_S)
    return max(1, min(max_jobs, math.ceil(total / room), int(total // MIN_JOB_WORK_S), math.ceil(sum(each) / max(each))))
