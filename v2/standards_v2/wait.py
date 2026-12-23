"""`standards wait` and `standards why`: a run's failures, all of them, each as soon as its job ends
(docs/v2/spec.md § 9). Works on both pipelines: version 2's runs by their job records, version 1's by
the annotations of its checks."""

from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path

from . import github, report

GREEN, RED, USAGE, STANDARDS = 0, 1, 2, 3
EVERY = 15          # seconds between two looks
APPEAR = 180        # how long a push may take to have a run
PATIENCE = 90 * 60  # how long to wait for a run that goes on


def head(root: Path) -> str:
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()


def say(f: dict, n: int | None = None) -> str:
    at = f"  {f['file']}{':' + str(f['line']) if f.get('line') else ''}\n" if f.get("file") else ""
    text = f"✗ {f'{n}. ' if n else ''}{f['name']} ({f['suite']})\n{at}"
    if f.get("message"):
        text += "  " + f["message"].replace("\n", "\n  ") + "\n"
    if f.get("output") and f["output"].strip() != (f.get("message") or "").strip():
        text += "".join(f"    {x}\n" for x in f["output"].splitlines()[-30:])
    if f.get("command"):
        text += f"  alone: {f['command']}\n"
    return text


def runs(repo: str, sha: str) -> list[dict]:
    return [r for r in github.get(f"repos/{repo}/actions/runs", head_sha=sha, per_page=50)["workflow_runs"]
            if r["path"].split("@")[0].endswith("/ci.yml") and r["event"] in ("pull_request", "push", "workflow_dispatch", "schedule")]


def records(repo: str, run_id: int, seen: set[int]) -> list[dict]:
    """The job records a run has left since the last look."""
    out = []
    for a in github.every(f"repos/{repo}/actions/runs/{run_id}/artifacts", "artifacts"):
        if a["name"].startswith("standards-job-") and a["id"] not in seen and not a["expired"]:
            seen.add(a["id"])
            for name, data in github.artifact(repo, a["id"]).items():
                if name.endswith(".json") and "/" not in name:
                    d = json.loads(data)
                    if "tests" in d and "steps" in d:
                        out.append(d)
    return out


def old_failures(repo: str, sha: str, seen: set[int]) -> list[dict]:
    """Version 1's: the annotations of each check that failed since the last look."""
    out = []
    for c in github.every(f"repos/{repo}/commits/{sha}/check-runs", "check_runs"):
        if c["id"] in seen or c["status"] != "completed" or c["conclusion"] not in ("failure", "timed_out") or c["name"].endswith("/ required"):
            continue
        seen.add(c["id"])
        for a in github.every(f"repos/{repo}/check-runs/{c['id']}/annotations"):
            if a["annotation_level"] == "failure" and not re.match(r"Process completed with exit code", a["message"]):
                real = not a["path"].startswith(".github")
                out.append({"suite": c["name"].removeprefix("ci / "), "name": a.get("title") or c["name"], "message": a["message"],
                            "file": a["path"] if real else None, "line": a["start_line"] if real else None})
    return out


def follow(root: Path, sha: str | None = None, out=print, now: bool = False) -> int:
    """Print every failure of the commit's run as it comes; end when the run does. `now` looks once."""
    repo, sha = github.here(root), sha or head(root)
    started, seen, failed, broke, run = time.monotonic(), set(), 0, [], None
    while True:
        found = runs(repo, sha)
        if found:
            # The newest attempt of the newest run of each event; a cancelled one was replaced.
            run = next((r for r in found if r["conclusion"] != "cancelled"), found[0])
            break
        if now or time.monotonic() - started > APPEAR:
            out(f"No CI run of {sha[:7]} in {repo}: is it pushed, with a pull request open?")
            return USAGE
        time.sleep(EVERY)
    out(f"{repo} {sha[:7]}: {run['html_url']}")
    while True:
        run = github.get(f"repos/{repo}/actions/runs/{run['id']}")
        done = run["status"] == "completed"
        jobs = records(repo, run["id"], seen)
        fresh = [f for j in jobs for f in report.failures({"jobs": [j]})] or (old_failures(repo, sha, seen) if not jobs else [])
        for f in fresh:
            failed += 1
            out(say(f, failed))
        broke += [s for j in jobs for s in report.broken({"jobs": [j]})]
        if done or now:
            break
        if time.monotonic() - started > PATIENCE:
            out("Still running after 90 minutes; `standards wait` again goes on from here.")
            return STANDARDS
        time.sleep(EVERY)
    if failed:
        out(f"{failed} failed. Fix all of them, then push once.")
        return RED
    if run["conclusion"] == "success":
        out("Green: everything passed.")
        return GREEN
    if not done:
        out("Still running; nothing failed so far.")
        return STANDARDS
    if run["conclusion"] == "cancelled":
        out("Cancelled: a newer push replaced it, or somebody stopped it.")
        return STANDARDS
    names = sorted({s["name"] for s in broke})
    out(f"Nothing of this change failed. The run did not finish for standards' own reason{': ' + ', '.join(names) if names else ''}. It is not yours to fix.")
    return STANDARDS
