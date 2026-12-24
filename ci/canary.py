#!/usr/bin/env python3
"""Every repository's own tests under this version of the pipeline, before the tag they call moves to it
(ARCHITECTURE.md § The workflow file and the pre-push hook).

    canary.py --sha COMMIT [repository…]

Each repository that calls the pipeline gets a branch for an hour: its default branch, with a ci.yml that
calls this commit. GitHub runs it there as it would any push, with that repository's own settings and
secrets. What fails there and does not fail on its default branch is this version's fault, and the tag
stays where it is. The branches are taken away whatever happens.

Its own log is public where this repository is, so a private repository is never named in it: only the
number of its run is, which its owner finds in the dashboard or in the repository."""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from standards_ci import github  # noqa: E402

BRANCH = "standards/run-canary-"
PIPELINE = re.compile(r"^(ci/|actions/|\.github/workflows/standards\.yml$)")
LIMIT = 150 * 60
RUNS = 20  # of a repository's default branch that are looked at for a green one
AT_ONCE = 3  # repositories: a plan gives an account so many machines, and a pull request that waits needs some
CI = """name: CI
run-name: Standards tries a new version
on:
  push:
    branches: ["{branch}"]
permissions:
  contents: write
  packages: write
  id-token: write
  attestations: write
  pull-requests: write
  issues: write
  statuses: write
  actions: read
jobs:
  ci:
    uses: {here}/.github/workflows/standards.yml@{sha}
    secrets: inherit
    with:
      mode: canary
      standards-ref: {sha}
"""


def changed(sha: str) -> bool:
    """Whether what runs in a repository differs from the version they call now."""
    done = subprocess.run(["git", "diff", "--name-only", "v2", sha], capture_output=True, text=True)
    return done.returncode != 0 or any(PIPELINE.match(f) for f in done.stdout.splitlines())


def users(here: str) -> list[dict]:
    """Every repository of the owner, private ones too, whose CI is this repository's pipeline."""
    found = []
    for repo in github.every("user/repos", affiliation="owner"):
        if repo["archived"] or repo["fork"] or repo["full_name"] == here:
            continue
        try:
            text = base64.b64decode(github.get(f"repos/{repo['full_name']}/contents/.github/workflows/ci.yml")["content"]).decode()
        except github.Error:
            continue
        if f"{here}/.github/workflows/standards.yml" in text:
            found.append(repo)
    return found


def start(name: str, base: str, here: str, sha: str) -> tuple[str, str]:
    """The branch, whose push starts the run. Returns the commit it is at, and the one it was made from."""
    branch, at = f"{BRANCH}{sha[:10]}", f"repos/{name}/git"
    head = github.get(f"{at}/ref/heads/{base}")["object"]["sha"]
    tree = github.call("POST", f"{at}/trees", {"base_tree": github.get(f"{at}/commits/{head}")["tree"]["sha"], "tree": [
        {"path": ".github/workflows/ci.yml", "mode": "100644", "type": "blob", "content": CI.format(branch=branch, here=here, sha=sha)}]})["sha"]
    commit = github.call("POST", f"{at}/commits", {"message": "Standards tries a new version of itself", "tree": tree, "parents": [head]})["sha"]
    end(name, sha)
    github.call("POST", f"{at}/refs", {"ref": f"refs/heads/{branch}", "sha": commit})
    return commit, head


def end(name: str, sha: str) -> None:
    try:
        github.call("DELETE", f"repos/{name}/git/refs/heads/{BRANCH}{sha[:10]}")
    except github.Error:
        pass  # it was not there; one that is left goes with the reconciler's `leftovers`


def record(name: str, run: dict) -> dict | None:
    """What a run says of itself, or None where nothing of it can be read."""
    for a in github.every(f"repos/{name}/actions/runs/{run['id']}/artifacts", "artifacts"):
        if a["name"] == "standards-record" and not a["expired"]:
            return json.loads(github.artifact(name, a["id"])["record.json"])
    return None


def bad(said: dict) -> dict[str, str]:
    """What failed: tests by their name, and what standards itself could not do."""
    out = {}
    for job in said["jobs"]:
        out |= {f"{job['suite']}: {t['name']}": t.get("message") or "failed" for t in job["tests"] if t["verdict"] in ("failed", "timed-out")}
        out |= {f"{job['suite']}: {s['name']} (standards')": s.get("error") or "did not work" for s in job["steps"] if not s["ok"]}
    return out


def before(name: str, base: str, head: str) -> dict[str, str] | None:
    """What fails there already, with the version it calls now: on the commit that was tried, and on its
    default branch as it is by now. None where that was not green in any of its last runs: a repository
    that is only being set up can show nothing of this version."""
    runs = github.get(f"repos/{name}/actions/workflows/ci.yml/runs", branch=base, status="completed", per_page=RUNS)["workflow_runs"]
    if not any(r["conclusion"] == "success" for r in runs):
        return None
    ended = [r for r in runs if r["conclusion"] in ("success", "failure")]
    out: dict[str, str] = {}
    for some in ([r for r in ended if r["head_sha"] == head], ended):
        for run in some:
            said = record(name, run)
            if said and said["mode"] == "main":
                out |= bad(said)
                break
    return out


def verdict(name: str, base: str, run: dict, head: str, private: bool = False) -> list[str] | None:
    """What this version breaks in one repository, or None where nothing can be said of it."""
    if run["conclusion"] == "success":
        return []
    if private:
        found = verdict(name, base, run, head)
        if found is None:
            return None
        return [f"a private repository: {len(found)} failed; run {run['id']}"] if found else []
    known = before(name, base, head)
    if known is None:
        return None
    said = record(name, run)
    if not said:
        return [f"{name}: the run ended as {run['conclusion']} and left no record: {run['html_url']}"]
    new = {k: v for k, v in bad(said).items() if k not in known}
    return [f"{name}: {k}: {v.splitlines()[0][:300]}\n    {run['html_url']}" for k, v in new.items()]


def main(argv: list[str], sleep=time.sleep) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sha", required=True)
    ap.add_argument("--always", action="store_true", help="also when the pipeline did not change")
    ap.add_argument("only", nargs="*")
    args = ap.parse_args(argv)
    here = os.environ["GITHUB_REPOSITORY"]
    if not args.always and not changed(args.sha):
        print("The pipeline is as it was: there is nothing to try.")
        return 0
    repos = [r for r in users(here) if not args.only or r["full_name"] in args.only]
    waiting, later, broken, began = {}, list(repos), [], time.monotonic()
    try:
        print(f"{len(repos)} repositories, {AT_ONCE} at a time", flush=True)
        while (waiting or later) and time.monotonic() - began < LIMIT:
            while later and len(waiting) < AT_ONCE:
                r = later.pop(0)
                waiting[r["full_name"]] = (r, *start(r["full_name"], r["default_branch"], here, args.sha), time.monotonic())
            sleep(60)
            for name, (r, commit, head, since) in list(waiting.items()):
                called = "a private repository" if r["private"] else name
                try:
                    runs = github.get(f"repos/{name}/actions/runs", head_sha=commit)["workflow_runs"]
                    if not runs or runs[0]["status"] != "completed":
                        if not runs and time.monotonic() - since > 1200:
                            raise github.Error(404, "GitHub started no run in 20 minutes")
                        continue
                    found = verdict(name, r["default_branch"], runs[0], head, r["private"])
                except github.Error as e:
                    if e.status == 0 or e.status >= 500:
                        continue
                    found = [f"{called}: its run cannot be read ({e})"]
                print(f"{called}: " + (f"fails, and was not green in its last {RUNS} runs either: not compared" if found is None else "fails" if found else "as before"), flush=True)
                broken += found or []
                end(name, args.sha)
                del waiting[name]
        broken += [f"{'a private repository' if r['private'] else r['full_name']}: not done after {LIMIT // 60} minutes" for r in [w[0] for w in waiting.values()] + later]
    finally:
        for name in waiting:
            end(name, args.sha)
    print("\n".join(broken) or f"The tests of {len(repos)} repositories say the same of this version as of the one they call.")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
