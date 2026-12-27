"""What the pull request of a merge already said (ARCHITECTURE.md § Flaky tests and quarantine): which tests
passed there, with this very code or with another, and which were flaky.

`main` runs everything again, and a pull request's own run cannot write the history `main` reads. So the plan
of a run on `main` fetches the record of the last run its pull request had. Without one nothing changes."""

from __future__ import annotations

import json

from . import changes, github, history, machine


def tree(root) -> str:
    """The content of the commit that is checked out: the same for a pull request, tried as it would be merged,
    and for its merge, when nothing else was merged between."""
    return changes.git(root, "rev-parse", "HEAD^{tree}").strip()


def said(repo: str, sha: str, here: str) -> dict | None:
    """{run, ended, passed, flaky}, with tests as suite::id. `passed` is empty unless that run had the content
    `here`: then a test that fails now failed for something that is not in the code."""
    pull = next((p for p in github.get(f"repos/{repo}/commits/{sha}/pulls") if p.get("merged_at") and p.get("merge_commit_sha") == sha), None)
    if not pull:
        return None
    runs = github.get(f"repos/{repo}/actions/runs", head_sha=pull["head"]["sha"], event="pull_request", status="completed", per_page=50)["workflow_runs"]
    for run in runs:
        if not run["path"].split("@")[0].endswith("/ci.yml") or machine.is_one(run) or run["conclusion"] == "cancelled":
            continue
        kept = [a for a in github.every(f"repos/{repo}/actions/runs/{run['id']}/artifacts", "artifacts") if a["name"] == "standards-record" and not a["expired"]]
        if kept:
            last = max(kept, key=lambda a: a.get("created_at", ""))
            return of(json.loads(github.artifact(repo, last["id"])["record.json"]), here)
    return None


def of(record: dict, here: str) -> dict | None:
    if record.get("mode") != "pr":
        return None
    tests = [(f"{j['suite']}::{t['id']}", t) for j in record["jobs"] for t in j["tests"] if t.get("id")]
    same = bool(here) and record.get("tree") == here
    return {"run": str(record["run_id"]), "ended": record["ended"],
            "passed": sorted({n for n, t in tests if t["verdict"] in ("passed", "flaky")}) if same else [],
            "flaky": sorted({n for n, t in tests if t["verdict"] == "flaky"})}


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
