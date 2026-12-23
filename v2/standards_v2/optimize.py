"""Splitting, ordering and time limits from history (docs/v2/spec.md § 6).

Pure functions over a `History`: each test's recent durations and failures. A repository never
tunes any of this; a test with no history is estimated from its suite.
"""

from __future__ import annotations

import math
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
