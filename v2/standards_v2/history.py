"""What each test did lately, kept as one JSON file per repository (docs/v2/spec.md § 6, § 7.3).

`main`'s runs write it and every run reads it: it decides how suites are split, in what order tests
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


def load(path: Path | None) -> dict:
    try:
        data = json.loads(path.read_text()) if path else {}
    except (OSError, ValueError):
        data = {}
    return data if data.get("version") == 1 else {"version": 1, "tests": {}}


def _day(when: str) -> datetime:
    return datetime.fromisoformat(when.replace("Z", "+00:00"))


def update(data: dict, record: dict) -> dict:
    """The history with a run in it. Flakes and failures count from every run; durations and clean runs
    from the ones that passed."""
    now = record["ended"]
    since = _day(now) - timedelta(days=FLAKY_DAYS)
    for job in record["jobs"]:
        if job.get("runner_seconds") and all(s["ok"] for s in job["steps"]):  # what a job of the suite took, and how much of it before its tests
            took = data.setdefault("suites", {}).setdefault(job["suite"], {"s": [], "fixed": []})
            took["s"] = [*took["s"], job["runner_seconds"]][-DURATIONS:]
            took["fixed"] = [*took["fixed"], round(max(0.0, job["runner_seconds"] - sum(t["seconds"] for t in job["tests"])), 1)][-DURATIONS:]
            took["seen"] = now
        for t in job["tests"]:
            if t["verdict"] == "skipped" or not t.get("id"):
                continue
            h = data["tests"].setdefault(f"{job['suite']}::{t['id']}", {"s": [], "flakes": [], "clean": 0})
            h["seen"] = now
            if t["verdict"] == "flaky":
                h["flakes"] = [*h["flakes"], now]
                h["clean"] = 0
            elif t["verdict"] in ("passed", "quarantined") and t.get("attempts", 1) == 1 and not t.get("failed_quarantined"):
                h["clean"] = h.get("clean", 0) + 1
            if t["verdict"] == "passed":
                h["s"] = [*h["s"], round(t["seconds"], 2)][-DURATIONS:]
            h["failed"] = t["verdict"] in ("failed", "timed-out")
            h["flakes"] = [f for f in h["flakes"] if _day(f) >= since]
            if len(h["flakes"]) >= FLAKES and not h.get("quarantined"):
                h["quarantined"], h["clean"] = now, 0
            elif h.get("quarantined") and h["clean"] >= CLEAN_RUNS:
                h.pop("quarantined")
                h["flakes"] = []
    old = _day(now) - timedelta(days=FORGET_DAYS)
    data["tests"] = {k: v for k, v in data["tests"].items() if _day(v.get("seen", now)) >= old}
    data["suites"] = {k: v for k, v in data.get("suites", {}).items() if _day(v["seen"]) >= old}
    return data


def seconds(data: dict) -> dict[str, float]:
    """What a job of each suite took lately (the 80th percentile), without the preparation of its runner."""
    return {k: percentile(v["s"], 80) for k, v in data.get("suites", {}).items() if v["s"]}


def tests(data: dict) -> dict[str, TestHistory]:
    return {k: TestHistory(durations=v.get("s", []), failed_recently=bool(v.get("failed")), flaky_recently=bool(v.get("flakes")))
            for k, v in data.get("tests", {}).items()}


def quarantined(data: dict, exempt: list[str] = ()) -> set[str]:
    return {k for k, v in data.get("tests", {}).items() if v.get("quarantined")} - set(exempt)


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
