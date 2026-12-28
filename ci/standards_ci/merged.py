"""What the pull request of a merge already said (ARCHITECTURE.md § Flaky tests and quarantine): which tests
passed there, with this very code or with another, and which were flaky.

`main` runs everything again, and a pull request's own run cannot write the history `main` reads. So the plan
of a run on `main` fetches the record of the last run its pull request had. Without one nothing changes.
A release takes over what passed on `main` or on the pull request with the very content it is made of."""

from __future__ import annotations

import json
import re

from . import changes, github, history, machine, uses

# What says something else on main: the checks of the change itself, which read its commits or its files alone.
OF_THE_CHANGE = ("hygiene", "secrets", "sync", "cmake-lint")
PART = re.compile(r"-(\d+)of(\d+)$")


def tree(root) -> str:
    """The content of the commit that is checked out: the same for a pull request, tried as it would be merged,
    and for its merge, when nothing else was merged between."""
    return changes.git(root, "rev-parse", "HEAD^{tree}").strip()


def _record(repo: str, run: dict) -> dict | None:
    """What a run left, by its last attempt."""
    if not run["path"].split("@")[0].endswith("/ci.yml") or machine.is_one(run) or run["conclusion"] == "cancelled":
        return None
    kept = [a for a in github.every(f"repos/{repo}/actions/runs/{run['id']}/artifacts", "artifacts") if a["name"] == "standards-record" and not a["expired"]]
    return uses.unfold(json.loads(github.artifact(repo, max(kept, key=lambda a: a.get("created_at", ""))["id"])["record.json"])) if kept else None


def released(repo: str, sha: str, here: str) -> dict | None:
    """{run, jobs} of the green run on `main` of the commit that is released, which has what it took over from the
    pull request; else of the pull request's own run. Each only with the content `here`."""
    try:
        for run in github.get(f"repos/{repo}/actions/runs", head_sha=sha, event="push", status="completed", per_page=50)["workflow_runs"]:
            got = _record(repo, run)
            if got and got.get("mode") == "main" and got.get("outcome") == "passed" and here and got.get("tree") == here:
                return {"run": str(got["run_id"]), "jobs": [j for j in got["jobs"] if j.get("id")]}
        got = said(repo, sha, here)
        return {"run": got["run"], "jobs": got["jobs"]} if got and got["jobs"] else None
    except (github.Error, KeyError, ValueError, TypeError) as e:
        print(f"What passed with this content is not known: {e}")
        return None


def said(repo: str, sha: str, here: str) -> dict | None:
    """{run, ended, passed, flaky}, with tests as suite::id. `passed` is empty unless that run had the content
    `here`: then a test that fails now failed for something that is not in the code."""
    pull = next((p for p in github.get(f"repos/{repo}/commits/{sha}/pulls") if p.get("merged_at") and p.get("merge_commit_sha") == sha), None)
    if not pull:
        return None
    runs = github.get(f"repos/{repo}/actions/runs", head_sha=pull["head"]["sha"], event="pull_request", status="completed", per_page=50)["workflow_runs"]
    for run in runs:
        got = _record(repo, run)
        if got:
            return of(got, here)
    return None


def of(record: dict, here: str) -> dict | None:
    if record.get("mode") != "pr":
        return None
    tests = [(f"{j['suite']}::{t['id']}", t) for j in record["jobs"] for t in j["tests"] if t.get("id")]
    same = bool(here) and record.get("tree") == here
    return {"run": str(record["run_id"]), "ended": record["ended"],
            "passed": sorted({n for n, t in tests if t["verdict"] in ("passed", "flaky")}) if same else [],
            "flaky": sorted({n for n, t in tests if t["verdict"] == "flaky"}),
            "jobs": [j for j in record["jobs"] if j.get("id")] if same and record.get("outcome") == "passed" else []}


def reuse(planned: list[dict], said: dict) -> tuple[list[dict], list[dict]]:
    """The jobs of a run on main, or of a release, that are still to run, and the records of those that are not: every part of the
    suite passed on the pull request, with this very content. An iPhone app is built again, because main hands it
    over. What a flaky test did was counted there."""
    by: dict[str, dict[int, dict]] = {}
    whole: dict[str, int] = {}
    for r in said["jobs"]:
        m = PART.search(r["id"])
        name, i, n = (r["id"][: m.start()], int(m[1]), int(m[2])) if m else (r["id"], 1, 1)
        by.setdefault(name, {})[i] = r
        whole[name] = n
    good = {name for name, parts in by.items() if len(parts) == whole[name] and any(r["tests"] for r in parts.values()) and all(
        all(s["ok"] for s in r["steps"]) and all(t["verdict"] in ("passed", "flaky", "quarantined", "skipped") for t in r["tests"]) for r in parts.values())}
    left, taken = [], set()
    for j in planned:
        name = PART.sub("", j["id"])
        if name in good and j["runner"] not in OF_THE_CHANGE and not j["runner"].startswith("iphone-"):
            taken.add(name)
        else:
            left.append(j)
    drop = ("changed_lines", "runner", "ended_seconds", "images", "gateway_misses", "cache_hits", "cache_misses")
    return left, [{**{k: v for k, v in r.items() if k not in drop}, "reused": said["run"], "took": r.get("took", r["runner_seconds"]), "runner_seconds": 0, "queue_seconds": 0,
                   "tests": [{**t, "verdict": "passed", "attempts": 1} if t["verdict"] == "flaky" else t for t in r["tests"]]} for name in sorted(taken) for _, r in sorted(by[name].items())]


def ask(repo: str, sha: str, here: str) -> dict | None:
    """`said`, for a run that goes on without it when GitHub does not answer."""
    try:
        got = said(repo, sha, here)
        if got:
            history._day(got["ended"])
        return got
    except (github.Error, KeyError, ValueError, TypeError) as e:
        print(f"What the pull request of this commit said is not known: {e}")
        return None
