"""What each test did lately, kept as one JSON file per repository (ARCHITECTURE.md § Flaky tests and quarantine).

`main`'s runs write it, with what the pull request of each merge saw, and every run reads it: it decides how suites are split, in what order tests
run and which are quarantined. It is kept small on purpose: 20 durations and 30 days of trouble a test.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .optimize import TestHistory, percentile

DURATIONS = 20
FLAKY_DAYS = 14
FLAKES = 2
CLEAN_RUNS = 20
FORGET_DAYS = 60  # a test not seen for this long is gone
PULLS = 50        # runs of pull requests that were counted: none counts twice


def load(path: Path | None) -> dict:
    try:
        data = json.loads(path.read_text()) if path else {}
    except (OSError, ValueError):
        data = {}
    return data if data.get("version") == 1 else {"version": 1, "tests": {}}


def _day(when: str) -> datetime:
    return datetime.fromisoformat(when.replace("Z", "+00:00"))


def update(data: dict, record: dict, said: dict | None = None, merged: dict | None = None, measured: frozenset | set = frozenset()) -> dict:
    """The history with a run in it. Flakes and failures count from every run; durations and clean runs
    from the ones that passed. A test the owner let out begins anew: what it did before does not count.
    `merged` is what the pull request of this commit saw (merged.py), whose flakes count too. The suites in
    `measured` have budgets, which are never quarantined: a number that comes and goes is the machine's."""
    now = record["ended"]
    since = _day(now) - timedelta(days=FLAKY_DAYS)
    if merged and merged["run"] not in data.get("pulls", []):
        data["pulls"] = [*data.get("pulls", []), merged["run"]][-PULLS:]
        for test in merged["flaky"]:
            if test.partition("::")[0] not in measured:
                h = data["tests"].setdefault(test, {"s": [], "flakes": [], "clean": 0, "seen": now})
                h["flakes"] = [*h["flakes"], merged["ended"]]
                h["clean"] = 0
    for test, out in ((said or {}).get("at") or {}).items():
        h = data["tests"].get(test)
        if h and test in said["release"]:
            h["flakes"] = [f for f in h["flakes"] if _day(f) > _day(out)]
            if h.get("quarantined") and _day(h["quarantined"]) <= _day(out):
                h.pop("quarantined")
    for test in (merged or {}).get("flaky", []):  # also one that this run did not run
        if test in data["tests"]:
            _hold(data["tests"][test], now, since)
    for job in record["jobs"]:
        busy = job.get("took", job.get("runner_seconds"))  # (one that was taken over from the pull request took it there)
        if busy and all(s["ok"] for s in job["steps"]):  # what a job of the suite took, and how much of it before its tests
            took = data.setdefault("suites", {}).setdefault(job["suite"], {"s": [], "fixed": []})
            took["s"] = [*took["s"], busy][-DURATIONS:]
            took["fixed"] = [*took["fixed"], round(max(0.0, busy - sum(t["seconds"] for t in job["tests"])), 1)][-DURATIONS:]
            took["seen"] = now
        for t in job["tests"]:
            if t["verdict"] == "skipped" or not t.get("id"):
                continue
            h = data["tests"].setdefault(f"{job['suite']}::{t['id']}", {"s": [], "flakes": [], "clean": 0})
            h["seen"] = now
            if t["verdict"] == "flaky" and job["suite"] not in measured:
                h["flakes"] = [*h["flakes"], now]
                h["clean"] = 0
            elif t["verdict"] in ("passed", "quarantined") and t.get("attempts", 1) == 1 and not t.get("failed_quarantined"):
                h["clean"] = h.get("clean", 0) + 1
            if t["verdict"] == "passed":
                h["s"] = [*h["s"], round(t["seconds"], 2)][-DURATIONS:]
            h["failed"] = t["verdict"] in ("failed", "timed-out")
            _hold(h, now, since)
            if h.get("quarantined") and h["clean"] >= CLEAN_RUNS:
                h.pop("quarantined")
                h["flakes"] = []
    for suite, pace in _paces(record["jobs"]).items():
        took = data["suites"][suite]
        took["pace"] = [*took.get("pace", []), pace][-DURATIONS:]
    old = _day(now) - timedelta(days=FORGET_DAYS)
    data["tests"] = {k: v for k, v in data["tests"].items() if _day(v.get("seen", now)) >= old}
    data["suites"] = {k: v for k, v in data.get("suites", {}).items() if _day(v["seen"]) >= old}
    return data


def _paces(jobs: list[dict]) -> dict[str, float]:
    """For each suite whose jobs all went well: the seconds its machines were busy, once they were prepared, for
    each second of its tests."""
    busy: dict[str, float] = {}
    tests: dict[str, float] = {}
    bad = {j["suite"] for j in jobs if not all(s["ok"] for s in j.get("steps", []))}
    for j in jobs:
        busy[j["suite"]] = busy.get(j["suite"], 0) + j.get("took", j.get("runner_seconds") or 0) - sum(s["seconds"] for s in j.get("steps", []))
        tests[j["suite"]] = tests.get(j["suite"], 0) + sum(t.get("seconds", 0) for t in j["tests"])
    return {s: round(busy[s] / tests[s], 3) for s in busy if s not in bad and tests[s] > 0 and busy[s] > 0}


def paces(data: dict) -> dict[str, float]:
    return {k: percentile(v["pace"], 50) for k, v in data.get("suites", {}).items() if v.get("pace")}


def _hold(h: dict, now: str, since: datetime) -> None:
    h["flakes"] = [f for f in h["flakes"] if _day(f) >= since]
    if len(h["flakes"]) >= FLAKES and not h.get("quarantined"):
        h["quarantined"], h["clean"] = now, 0


def seconds(data: dict) -> dict[str, float]:
    """What a job of each suite took lately (the 80th percentile), without the preparation of its runner."""
    return {k: percentile(v["s"], 80) for k, v in data.get("suites", {}).items() if v["s"]}


def tests(data: dict) -> dict[str, TestHistory]:
    last = {k: _day(v["seen"]) for k, v in data.get("suites", {}).items() if v.get("seen")}

    def gone(test: str, seen: str | None) -> bool:
        suite = test.partition("::")[0]
        return bool(seen) and suite in last and _day(seen) < last[suite]
    return {k: TestHistory(durations=v.get("s", []), failed_recently=bool(v.get("failed")), flaky_recently=bool(v.get("flakes")), gone=gone(k, v.get("seen")))
            for k, v in data.get("tests", {}).items()}


def hold(text: str | None) -> dict:
    """What the owner said about quarantine, from the repository's variable STANDARDS_QUARANTINE (the
    dashboard writes it): tests put there by hand, tests let out though the history would keep them, and
    when each was let out. Without a time, one is let out for good. Text that is not that is nothing said:
    a variable never stops a run."""
    try:
        said = json.loads(text or "{}")
        at = {str(k): v for k, v in dict(said.get("at") or {}).items() if _day(v).tzinfo}
        return {**{k: [str(x) for x in said.get(k, [])] for k in ("add", "release")}, "at": at}
    except (ValueError, AttributeError, TypeError):
        return {"add": [], "release": [], "at": {}}


def quarantined(data: dict, exempt: list[str] = (), said: dict | None = None) -> set[str]:
    said = said or hold(None)
    held = {k: v["quarantined"] for k, v in data.get("tests", {}).items() if v.get("quarantined")}
    # What was let out decides again, until it has flaked its way back since.
    out = {t for t in said["release"] if not (t in held and t in said["at"] and _day(held[t]) > _day(said["at"][t]))}
    return (set(held) | set(said["add"])) - out - set(exempt)


def held(data: dict, tests: set[str]) -> list[dict]:
    """The quarantined tests as a record has them: since when, and how near each is to coming back."""
    known = data.get("tests", {})
    return [{"test": t, "since": str(known.get(t, {}).get("quarantined") or ""), "clean": known.get(t, {}).get("clean", 0), "needs": CLEAN_RUNS} for t in sorted(tests)]


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
