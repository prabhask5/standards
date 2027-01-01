"""`standards wait` and `standards why`: a run's failures, all of them, each as soon as its job ends
(ARCHITECTURE.md § Waiting for a run). Works on both pipelines: version 2's runs by their job records, version 1's by
the annotations of its checks."""

from __future__ import annotations

import json
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import changes, github, machine, night, report, review

GATE = "standards / required"  # the dashboard's check (dashboard/gate.go): green when all but the last job has passed
GREEN, RED, USAGE, STANDARDS, REVIEW = 0, 1, 2, 3, 4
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
            if r["path"].split("@")[0].endswith("/ci.yml") and not machine.is_one(r) and not (r.get("display_title") or "").startswith(night.TITLE) and r["event"] in ("pull_request", "push", "workflow_dispatch", "schedule")]


def records(repo: str, run_id: int, seen: set[int], out_=None) -> list[dict]:
    """The job records a run has left since the last look. Each is a file of its own at GitHub: many are read at once, and
    `out_` hears how far that is."""
    out, new = [], []
    for a in github.every(f"repos/{repo}/actions/runs/{run_id}/artifacts", "artifacts"):
        if a["name"].startswith("standards-job-") and a["id"] not in seen and not a["expired"]:
            new.append(a["id"])
    if out_ and new:
        out_(f"Reading what {len(new)} {'job' if len(new) == 1 else 'jobs'} left at GitHub …")
    began, said = time.monotonic(), time.monotonic()
    with ThreadPoolExecutor(8) as pool:
        for n, (ident, files) in enumerate(zip(new, pool.map(lambda i: github.artifact(repo, i), new)), 1):
            seen.add(ident)
            for name, data in files.items():
                if name.endswith(".json") and "/" not in name:
                    d = json.loads(data)
                    if "tests" in d and "steps" in d:
                        out.append(d)
            if out_ and time.monotonic() - said > 5:
                said = time.monotonic()
                out_(f"  {n} of {len(new)}, {said - began:.0f} s")
    return out


def from_comment(repo: str, sha: str) -> list[dict]:
    """The failures as the pull request's comment has them, for a place that cannot reach the store
    GitHub keeps artifacts in: the comment comes from GitHub's own API."""
    for p in github.get(f"repos/{repo}/commits/{sha}/pulls"):
        for c in github.every(f"repos/{repo}/issues/{p['number']}/comments"):
            if c["body"].startswith(report.MARK) and sha[:7] in c["body"]:
                return report.read(c["body"])
    return []


def noted(repo: str, sha: str, seen: set[int], new: bool = False) -> list[dict]:
    """The annotations of each check that failed since the last look: all there is where artifacts cannot
    be fetched, and of another pipeline's runs."""
    out = []
    for c in github.every(f"repos/{repo}/commits/{sha}/check-runs", "check_runs"):
        if c["id"] in seen or c["status"] != "completed" or c["conclusion"] not in ("failure", "timed_out") or c["name"].endswith(("/ required", "/ one suite", "/ nightly fix")):
            continue
        seen.add(c["id"])
        for a in github.every(f"repos/{repo}/check-runs/{c['id']}/annotations"):
            if a["annotation_level"] == "failure" and not re.match(r"Process completed with exit code", a["message"]):
                if new and not a.get("title"):
                    continue  # a problem matcher of an action read the log: standards says the same, with a title
                real = not a["path"].startswith(".github")
                message, _, command = a["message"].rpartition("\n") if c["app"]["slug"] == "github-actions" and "\n" in a["message"] and new else (a["message"], "", "")
                out.append({"suite": c["name"].rpartition(" / ")[2], "name": a.get("title") or c["name"], "message": message, "command": command or None,
                            "file": a["path"] if real else None, "line": a["start_line"] if real else None})
    return out


def reviewed(root: Path, repo: str, sha: str, out) -> list[str]:
    """Post the review and the pictures that are in the checkout, and say what is still due. A review of another
    checkout's commit is not looked at, and one that could not be posted is still due: nobody can see it."""
    if not sha.startswith(head(root)[:7]):
        return []
    try:
        return review.post(root, repo, changes.base(root), head(root), out)
    except github.Error as e:
        out(f"The review was not posted: {e}")
        return [f"the review is not on the pull request ({e}): `standards wait` again posts it"]


def passed_already(repo: str, sha: str) -> bool:
    """Whether the dashboard has said that everything passed, which the rule takes for it: the run's last job, which
    only adds up what the others did, may still wait for a machine."""
    try:
        said = github.get(f"repos/{repo}/commits/{sha}/check-runs", check_name=GATE)["check_runs"]
    except github.Error:
        return False
    return bool(said) and max(said, key=lambda c: c["id"])["conclusion"] == "success"


def follow(root: Path, sha: str | None = None, out=print, now: bool = False) -> int:
    """Print every failure of the commit's run as it comes; end when the run does. `now` looks once."""
    repo, sha = github.here(root), sha or head(root)
    started, seen, failed, broke, run = time.monotonic(), set(), 0, [], None
    doubt: dict[str, dict] = {}  # what a new machine has to say first, by job and test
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
    fetches, two, jobs, checks = True, False, [], set()
    due = reviewed(root, repo, sha, out)
    if due and not now:
        out("Meanwhile, without waiting for CI (`standards review` says how):\n" + "\n".join(f"- {x}" for x in due))
    while True:
        run = github.get(f"repos/{repo}/actions/runs/{run['id']}")
        done = run["status"] == "completed"
        early = not done and run["event"] == "pull_request" and passed_already(repo, sha)
        if fetches:
            try:
                jobs = records(repo, run["id"], seen)
            except github.Error as e:
                if e.status:
                    raise
                fetches = False
        two = two or run["path"] and any(a["name"] == "standards-plan" for a in github.get(f"repos/{repo}/actions/runs/{run['id']}/artifacts")["artifacts"])
        if fetches and two:
            fresh = []
            for j in sorted(jobs, key=lambda j: "only" in j):  # a job's first record before its second
                for f in report.failures({"jobs": [j]}):
                    if f["id"] in j.get("doubt", []):
                        doubt[f"{j['id']}::{f['id']}"] = f
                        out(f"… {f['name']} ({f['suite']}) failed, which may be the machine's: it runs once more on a new one.")
                    else:
                        fresh.append(f)
                said = {t.get("id") for t in j["tests"]}
                for i in j.get("only", []):
                    if i in said:
                        doubt.pop(f"{j['id']}::{i}", None)
            if done and run["conclusion"] == "failure":  # no other machine cleared them
                fresh += doubt.values()
        else:
            fresh = noted(repo, sha, checks, new=bool(two))
        for f in fresh:
            failed += 1
            out(say(f, failed))
        broke += [s for j in jobs for s in report.broken({"jobs": [j]})]
        if done or now or early and not failed:
            break
        if time.monotonic() - started > PATIENCE:
            out("Still running after 90 minutes; `standards wait` again goes on from here.")
            return STANDARDS
        time.sleep(EVERY)
    if done and two and not fetches:
        whole = from_comment(repo, sha)
        if len(whole) > failed:  # GitHub shows ten annotations of a job; the comment has them all
            out("The whole report:\n")
            for n, f in enumerate(whole, 1):
                out(say(f, n))
            failed = len(whole)
    if failed:
        out(f"{failed} failed. Fix all of them, then push once.")
        return RED
    if run["conclusion"] == "success" or early:
        if due:
            out("Everything passed, and this is left:\n" + "\n".join(f"- {x}" for x in due)
                + "\n`standards review` says how to have it reviewed. `standards wait` again posts the review and the pictures.")
            return REVIEW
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
