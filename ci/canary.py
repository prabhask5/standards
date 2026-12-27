#!/usr/bin/env python3
"""Every repository's own tests under this version of the pipeline, before the tag they call moves to it
(ARCHITECTURE.md § The workflow file and the pre-push hook).

    canary.py --sha COMMIT [--found FILE] [repository…]
    canary.py --sha COMMIT --tell FILE            what was found, in this repository's one issue for it

Each repository that calls the pipeline gets a branch for an hour: its default branch, with a ci.yml that
calls this commit. GitHub runs it there as it would any push, with that repository's own settings and
secrets. What fails there, fails again in a second run of its suites, and does not fail on its default
branch is this version's fault, and the tag stays where it is. The branches are taken away whatever happens.

Its own log is public where this repository is, so a private repository is never named in it: only the
number of its run is, which its owner finds in the dashboard or in the repository."""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from standards_ci import github, machine  # noqa: E402

BRANCH = "standards/run-canary-"
PIPELINE = re.compile(r"^(ci/(?!(canary|neighbours|supply)\.py$)|actions/|\.github/workflows/standards\.yml$)")
LIMIT = 330 * 60  # a day with many pull requests leaves it few machines, and waiting is nobody's fault
RUNS = 20  # of a repository's default branch that are looked at for a green one
NOTHING = "the run left no record"
MARK, TITLE = "<!-- standards:canary -->", "The newest version of standards is held back"
AT_ONCE = 3  # repositories, whatever the machines: more only while none of their jobs waits for one
GIVES_WAY = 60 * 60  # with nothing of its own running it lets others go first for so long, and then begins one all the same
OUTDATED = 3  # the exit code of a trial that a newer version made pointless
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
      suite: "{suites}"
      standards-ref: {sha}
"""


@dataclass
class Try:
    """One repository's run at this version, and what failed in the one before it."""

    repo: dict
    commit: str
    head: str  # the commit of the default branch it was made from
    since: float = field(default_factory=time.monotonic)
    first: dict[str, str] | None = None
    waits: bool = True  # a job of it waits for a machine, or it is too new to tell


def changed(sha: str) -> bool:
    """Whether what runs in a repository differs from the version they call now."""
    done = subprocess.run(["git", "diff", "--name-only", "v2", sha], capture_output=True, text=True)
    return done.returncode != 0 or any(PIPELINE.match(f) for f in done.stdout.splitlines())


def outdated(here: str, sha: str) -> bool:
    """Whether `main` has a newer version of the pipeline by now: that one is tried next, with this one in it."""
    try:
        since = github.get(f"repos/{here}/compare/{sha}...main")
        return since["status"] == "ahead" and any(PIPELINE.match(f["filename"]) for f in since.get("files", []))
    except (github.Error, KeyError):
        return False


def stop(name: str, commit: str) -> None:
    """End a trial's run: taking its branch away does not."""
    try:
        for run in github.get(f"repos/{name}/actions/runs", head_sha=commit)["workflow_runs"]:
            if run["status"] != "completed":
                github.call("POST", f"repos/{name}/actions/runs/{run['id']}/cancel")
    except github.Error as e:
        print(f"A trial's run goes on to its end: {e.status}", flush=True)  # (no name: it may be a private one)


def takes(repo: dict) -> float:
    """How long its default branch takes, by the middle one of its last green runs; 0 where that is not known."""
    at = lambda run, key: datetime.fromisoformat(run[key].replace("Z", "+00:00")).timestamp()  # noqa: E731
    try:
        runs = github.get(f"repos/{repo['full_name']}/actions/workflows/ci.yml/runs", branch=repo["default_branch"], event="push", status="success", per_page=5)["workflow_runs"]
        return statistics.median([at(r, "updated_at") - at(r, "run_started_at") for r in runs] or [0.0])
    except (github.Error, KeyError):
        return 0.0


def waits(name: str, run: dict) -> bool:
    """Whether a job of the run has no machine yet: then there is none for a pull request either."""
    if run["status"] != "in_progress":
        return run["status"] != "completed"
    return any(j["status"] != "completed" and j["status"] != "in_progress" for j in github.every(f"repos/{name}/actions/runs/{run['id']}/jobs", "jobs"))


def others_wait(names: list[str]) -> bool:
    """Whether a job that is no trial's waits for a Linux machine, in any of these repositories. (GitHub has few
    Macs, and what waits for one of those is not helped by a machine that is left free.)"""
    try:
        for name in names:
            for status in ("queued", "in_progress"):
                for run in github.get(f"repos/{name}/actions/runs", status=status, per_page=50)["workflow_runs"]:
                    if run["status"] != "completed" and not str(run.get("head_branch") or "").startswith(BRANCH) and any(
                            j.get("status") == "queued" and any(x.startswith("ubuntu") for x in j.get("labels", []))
                            for j in github.every(f"repos/{name}/actions/runs/{run['id']}/jobs", "jobs")):
                        return True
    except github.Error:
        pass  # not known: the trial goes on as if there were none
    return False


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


def start(name: str, base: str, here: str, sha: str, suites: str = "") -> tuple[str, str]:
    """The branch, whose push starts the run: of every suite, or of those named. Returns the commit it is at,
    and the one it was made from."""
    branch, at = f"{BRANCH}{sha[:10]}", f"repos/{name}/git"
    head = github.get(f"{at}/ref/heads/{base}")["object"]["sha"]
    tree = github.call("POST", f"{at}/trees", {"base_tree": github.get(f"{at}/commits/{head}")["tree"]["sha"], "tree": [
        {"path": ".github/workflows/ci.yml", "mode": "100644", "type": "blob", "content": CI.format(branch=branch, here=here, sha=sha, suites=suites)}]})["sha"]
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
    kept = [a for a in github.every(f"repos/{name}/actions/runs/{run['id']}/artifacts", "artifacts") if a["name"] == "standards-record" and not a["expired"]]
    if not kept:
        return None
    last = max(kept, key=lambda a: a.get("created_at", ""))  # a run that was started again has one of each attempt
    return json.loads(github.artifact(name, last["id"])["record.json"])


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
    runs = [r for r in runs if not machine.is_one(r)]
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


def verdict(name: str, base: str, run: dict, head: str) -> dict[str, str] | None:
    """What fails with this version and not with the one it calls, or None where nothing can be said of it."""
    if run["conclusion"] == "success":
        return {}
    known = before(name, base, head)
    if known is None:
        return None
    said = record(name, run)
    if not said:
        return {NOTHING: f"it ended as {run['conclusion']}"}
    return {k: v for k, v in bad(said).items() if k not in known}


def suites(found: dict[str, str]) -> str:
    """The suites of what failed, as the pipeline takes them; nothing, which is all of them, where that is not known."""
    return "" if NOTHING in found else ",".join(sorted({k.partition(":")[0] for k in found}))


def tell(here: str, sha: str, found: str) -> None:
    """Holding a version back is no failure of this repository's `main`, so it is said in an issue, which closes
    when a version passes."""
    url = f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{here}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}"
    github.upsert_issue(here, MARK, TITLE, found and f"{MARK}\n`{sha[:7]}` fails tests of repositories that pass with the version they call now. "
                        f"The tag stays where it is, and nothing changes for them.\n\n```\n{found[:50_000]}\n```\n\n[The run]({url}). <sub>Closed by itself when a version passes.</sub>" or None)


def main(argv: list[str], sleep=time.sleep) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sha", required=True)
    ap.add_argument("--always", action="store_true", help="also when the pipeline did not change")
    ap.add_argument("--found", metavar="FILE", help="where what holds the version back is written")
    ap.add_argument("--tell", metavar="FILE", help="say what that file has, or that there is nothing, in the issue")
    ap.add_argument("only", nargs="*")
    args = ap.parse_args(argv)
    here = os.environ["GITHUB_REPOSITORY"]
    if args.tell:
        tell(here, args.sha, Path(args.tell).read_text().strip() if os.path.isfile(args.tell) else "")
        return 0
    if not args.always and not changed(args.sha):
        print("The pipeline is as it was: there is nothing to try.")
        return 0
    repos = [r for r in users(here) if not args.only or r["full_name"] in args.only]
    # The one that takes longest begins first, so that nothing is left to wait for alone at the end.
    later, broken, began = sorted(repos, key=takes, reverse=True), [], time.monotonic()
    waiting: dict[str, Try] = {}
    everywhere = [here, *(r["full_name"] for r in repos)]
    idle = began  # since when nothing of the trial runs
    try:
        print(f"{len(repos)} repositories, {AT_ONCE} at a time and more while there are machines", flush=True)
        while (waiting or later) and time.monotonic() - began < LIMIT:
            # Nobody waits for a trial: whoever has a job without a machine goes first.
            if waiting:
                idle = time.monotonic()
            now = 0 if not later else AT_ONCE - len(waiting) if len(waiting) < AT_ONCE else int(not any(t.waits for t in waiting.values()))
            if now and others_wait(everywhere):
                now = int(not waiting and time.monotonic() - idle > GIVES_WAY)
            for r in later[:now]:
                later.remove(r)
                waiting[r["full_name"]] = Try(r, *start(r["full_name"], r["default_branch"], here, args.sha))
            sleep(60)
            # Past the half it is brought to its end: with many merges in a day, `v2` would never move.
            if len(later) + len(waiting) > len(repos) / 2 and outdated(here, args.sha):
                for name, t in waiting.items():
                    stop(name, t.commit)
                print("There is a newer version by now, which is tried instead.")
                return OUTDATED
            for name, t in list(waiting.items()):
                hidden, base = t.repo["private"], t.repo["default_branch"]
                called = "a private repository" if hidden else name
                try:
                    runs = github.get(f"repos/{name}/actions/runs", head_sha=t.commit)["workflow_runs"]
                    if not runs or runs[0]["status"] != "completed":
                        if not runs and time.monotonic() - t.since > 1200:
                            raise github.Error(404, "GitHub started no run in 20 minutes")
                        t.waits = not runs or waits(name, runs[0])
                        continue
                    found = verdict(name, base, runs[0], t.head)
                    if found and t.first is None:
                        # A test that now and then fails must not look like this version's fault: only its suites, once more.
                        print(f"{called}: {len(found)} failed; run once more" + ("" if hidden else ": " + "; ".join(found)), flush=True)
                        waiting[name] = Try(t.repo, *start(name, base, here, args.sha, suites(found)), first=found)
                        continue
                    if found and t.first and NOTHING not in t.first and NOTHING not in found:
                        found = {k: v for k, v in found.items() if k in t.first}
                    said = [f"a private repository: {len(found)} failed; run {runs[0]['id']}"] if found and hidden else \
                        [f"{name}: {k}: {v.splitlines()[0][:300]}\n    {runs[0]['html_url']}" for k, v in (found or {}).items()]
                except github.Error as e:
                    if e.status == 0 or e.status >= 500:
                        continue
                    found, said = {}, [f"{called}: its run cannot be read ({e})"]
                print(f"{called}: " + (f"fails, and was not green in its last {RUNS} runs either: not compared" if found is None else "fails" if said
                                       else "as before: nothing failed twice" if t.first else "as before"), flush=True)
                broken += said
                end(name, args.sha)
                del waiting[name]
        broken += [f"{'a private repository' if r['private'] else r['full_name']}: not done after {LIMIT // 60} minutes" for r in [t.repo for t in waiting.values()] + later]
    finally:
        for name in waiting:
            end(name, args.sha)
    if args.found and broken:
        Path(args.found).write_text("\n".join(broken))
    print("\n".join(broken) or f"The tests of {len(repos)} repositories say the same of this version as of the one they call.")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
