#!/usr/bin/env python3
"""An empty repository becomes an iPhone app with the one command, and goes through every suite of an app on a Mac:
what each app of a repository does, with an app that is made for it. `hello.py [SUITE …]` runs only those."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HERE / "ci"))
from standards_ci import config, discover, job, plan, report, wait  # noqa: E402


def make(root: Path) -> None:
    run = lambda *a: subprocess.run(a, cwd=root, check=True)
    run("git", "init", "-q", "-b", "main")
    run(sys.executable, str(HERE / "ci/standards.py"), "iphone", "new", "--name", "Hello", "--id", "hello", "--with", "widgets,share,notifications")
    run("git", "add", "-A")
    run("git", "-c", "user.name=alex", "-c", "user.email=alex@example.com", "commit", "-qm", "An iPhone app")


def main(only: list[str]) -> int:
    root = Path(tempfile.mkdtemp(prefix="hello-", dir=os.environ.get("RUNNER_TEMP"))).resolve() / "hello"
    root.mkdir()
    make(root)
    out = Path(os.environ.get("STANDARDS_KEEP") or root.parent / "out")
    records = []
    for name, suite in discover.suites(root, config.load(root)).items():
        if not name.startswith("iphone-") or only and name not in only:
            continue
        r = job.run(root, {"id": name, "tier": plan.tier(suite)}, suite, out)
        print(f"{job.state(r)}: {name}, {r['runner_seconds']:.0f} s", *(f"\n    {t['verdict']}: {t['name']}, {t['seconds']:.1f} s" for t in r["tests"]), *(f"\n    {s['name']}: {s['error']}" for s in r["steps"] if not s["ok"]), sep="", flush=True)
        records.append(r)
    for n, f in enumerate(report.failures({"jobs": records}), 1):
        print(wait.say(f, n))
    shutil.rmtree(root.parent, ignore_errors=True)
    print(json.dumps({r["suite"]: job.state(r) for r in records}))
    return 0 if records and all(job.state(r) == "passed" for r in records) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
