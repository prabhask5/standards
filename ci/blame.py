#!/usr/bin/env python3
"""Whose failure a failed night is (ARCHITECTURE.md § Whose night it was).

    blame.py [repository…]

A trial of a new version leaves out what its change cannot matter to (canary.py), and a night runs everything. So a
night is where a mistake of that choice shows: a suite is red, nothing of the repository was changed for it, and `v2` has
moved since its last green night. Then what failed runs once more on the same commit with the version of that green
night. What passes there, and fails again with the version of the failed night, is standards' own.

That is said in one issue of this repository, and in the night's own issue in the repository, where it no longer counts
as that repository's failure. Everything else stays as it was. This repository's log may be public, so a private
repository is never named in it."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import affects  # noqa: E402
import canary  # noqa: E402
from standards_ci import github, night  # noqa: E402

MARK, TITLE = "<!-- standards:nights -->", "A night fails because of standards"
MOVED = "standards / v2"  # what canary.yml writes on a commit as the tag moves to it
LIMIT = 300 * 60  # for one repository, with the wait for its machines
SHOWN = 5  # of a suite's tests, in the issue


def called(run: dict, here: str) -> str:
    """The commit of standards a run used, as GitHub has it."""
    return next((w["sha"] for w in run.get("referenced_workflows") or [] if w["path"].startswith(f"{here}/.github/workflows/standards.yml@")), "")


def green(name: str, before: str) -> dict | None:
    """The last night that passed, of those that began before this moment."""
    runs = [r for event in ("schedule", "workflow_dispatch") for r in github.get(f"repos/{name}/actions/workflows/ci.yml/runs", event=event, status="success", per_page=100)["workflow_runs"]
            if (event == "schedule" or r.get("display_title") == "Nightly") and r["created_at"] < before]
    return max(runs, key=lambda r: r["created_at"], default=None)


def failed(record: dict | None, suite: str) -> set[str]:
    return {t["name"] for t in night._bad(night.units(record or {"jobs": []}).get(suite, []))}


def fine(record: dict | None, suite: str) -> set[str]:
    """What of a suite passed in a run."""
    return {t["name"] for j in night.units(record or {"jobs": []}).get(suite, []) for t in j["tests"] if t["verdict"] in ("passed", "flaky", "quarantined")}


def run(repo: dict, here: str, commit: str, version: str, suites: list[str], sleep) -> dict | None:
    """The record of these suites on one commit with one version of standards, or None where that tells nothing."""
    name, began = repo["full_name"], time.monotonic()
    while canary.others_wait([here, name]) and time.monotonic() - began < canary.GIVES_WAY:
        sleep(60)  # nobody waits for this
    made, _ = canary.start(name, repo["default_branch"], here, version, ",".join(suites), commit=commit)
    try:
        while time.monotonic() - began < LIMIT:
            sleep(60)
            try:
                runs = github.get(f"repos/{name}/actions/runs", head_sha=made)["workflow_runs"]
                if runs and runs[0]["status"] == "completed":
                    return canary.record(name, runs[0])
                if not runs and time.monotonic() - began > canary.GIVES_WAY + 1200:
                    return None
            except github.Error as e:
                if e.status and e.status < 500:
                    raise
        return None
    finally:
        canary.end(name, version, canary.NIGHT)


def only_at_night(name: str, commit: str) -> tuple[set[str], set[str]]:
    """The suites that do more in a night than when somebody asks for them, of which a pass says nothing, and those no
    trial runs."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        have = night.exists(root) if canary.clone(name, root, commit) else {}
    return {n for n, s in have.items() if s.runner in night.WIDER}, {n for n, s in have.items() if s.nightly == "only" or "@" in n}


def judge(root: Path, here: str, repo: dict, sleep=time.sleep) -> tuple[dict, str]:
    """What of a repository's failed night is standards', by suite, and what was found, for the log.
    {suite: {old, new, tests, whole}}, `whole` where all that failed of it is."""
    name = repo["full_name"]
    _, state = night.find(name)
    if not state or not state["left"]:
        return {}, "no failed night"
    the = github.get(f"repos/{name}/actions/runs/{state['run']}")
    new = state.get("standards") or called(the, here)
    if state.get("judged") == f"{state['run']} {new}":
        return {n: w for n, w in state.get("ours", {}).items() if n in state["left"]}, "said before"
    last = green(name, the["created_at"])
    old = called(last, here) if last else ""
    if not old or not new:
        return {}, "no green night to compare with"
    out, why = {}, "the version of its last green night"
    if old != new and affects.Change(root, old, new).any:
        out, why = compare(here, repo, state, old, new, sleep)
    # What it says is written into the issue as it is by now: a run may have changed it meanwhile.
    issue, state = night.find(name)
    if issue and state and str(state["run"]) == str(the["id"]):
        state |= {"judged": f"{the['id']} {new}", "ours": {n: w for n, w in out.items() if n in state["left"]}}
        detail = night.STATE.sub("", issue["body"].partition(night.DETAIL)[2]).strip()
        body = night.body(name, state, detail)
        github.call("PATCH", f"repos/{name}/issues/{issue['number']}", {"body": body if len(body) < 65_000 else night.body(name, state, "")})
    return out, why


def compare(here: str, repo: dict, state: dict, old: str, new: str, sleep) -> tuple[dict, str]:
    name, out = repo["full_name"], {}
    # (What standards could not finish was never the repository's failure, and a check of the night tries it again.)
    asked = {n: w.get("tried") or state["commit"] for n, w in state["left"].items() if w["failed"]}
    for commit in dict.fromkeys(asked.values()):
        wide, rare = only_at_night(name, commit)
        suites = [n for n, c in asked.items() if c == commit and n not in wide]
        if not suites:
            continue
        bad = {n: failed(night._by_id(name, state["left"][n]["run"]), n) for n in suites}
        with_old = run(repo, here, commit, old, suites, sleep)
        better = {n: bad[n] & fine(with_old, n) for n in suites if bad[n] & fine(with_old, n)}
        if not better:
            continue
        again = run(repo, here, commit, new, list(better), sleep)  # (or it only fails now and then)
        for n, tests in better.items():
            if tests := sorted(tests & failed(again, n)):
                out[n] = {"old": old, "new": new, "tests": tests[:SHOWN], "failed": len(tests), "whole": len(tests) == len(bad[n]), "rare": n in rare}
    return out, f"{len(out)} of {len(asked)} suites are standards'"


# ---- the issue ------------------------------------------------------------------------------------


def moves(root: Path, here: str, old: str, new: str) -> list[tuple[str, str]]:
    """The versions the tag moved through from one to the other, the newest first, each with what it brought."""
    log = subprocess.run(["git", "log", "--first-parent", "--format=%H%x00%s", f"{old}..{new}"], cwd=root, capture_output=True, text=True).stdout
    out = []
    for line in log.splitlines():
        commit, _, title = line.partition("\0")
        try:
            was = commit == new or any(s["context"] == MOVED for s in github.get(f"repos/{here}/commits/{commit}/status")["statuses"])
        except github.Error:
            was = True
        out.append((commit, title, was))
    versions: list[tuple[str, str]] = []
    for commit, title, was in out:  # (what is not a version by itself came with the next one)
        if was:
            versions.append((commit, title))
        elif versions:
            versions[-1] = (versions[-1][0], f"{versions[-1][1]}; {title}")
    return versions


def tried(name: str, version: str) -> set[str]:
    """The suites the trial of a version ran in a repository."""
    runs = github.get(f"repos/{name}/actions/runs", branch=f"{canary.BRANCH}{version[:10]}", per_page=10)["workflow_runs"]
    return {j["suite"] for r in runs for j in (canary.record(name, r) or {"jobs": []})["jobs"]}


def text(root: Path, here: str, found: list[tuple[dict, dict]]) -> str | None:
    """The one issue for all of them, or None where there is nothing to say."""
    if not found:
        return None
    lines = [MARK, "A suite passed in a repository's last green night, and fails now on the same commit only because `v2` has moved. It does not count as that repository's failure. "
             "When a version mends it, its night is checked again by itself, and this closes.", ""]
    for repo, ours in found:
        name, hidden = repo["full_name"], repo["private"]
        lines.append(f"### {'A private repository' if hidden else name}\n")
        for suite, w in ours.items():
            tests = "" if hidden else "".join(f"\n  - {t}" for t in w["tests"]) + (f"\n  - and {w['failed'] - len(w['tests'])} more" if w["failed"] > len(w["tests"]) else "")
            lines.append(f"- **{'A suite' if hidden else suite}**: {w['failed']} failed{'' if w['whole'] else ', and more that is its own'}{tests}")
        first = next(iter(ours.values()))
        lines.append(f"\n`v2` has moved from `{first['old'][:7]}`, which is good, to `{first['new'][:7]}`:\n")
        for commit, title in moves(root, here, first["old"], first["new"]):
            ran = tried(name, commit)
            left = [s for s, w in ours.items() if not w["rare"] and s.partition("@")[0] not in ran]
            rare = [s for s, w in ours.items() if w["rare"]]
            said = [f"its trial left out {'it' if hidden else ', '.join(left)}"] if left else []
            said += [f"no trial runs {'it' if hidden else ', '.join(rare)}, only a night"] if rare else []
            lines.append(f"- [`{commit[:7]}`]({github.WEB}/{here}/commit/{commit}) {title}" + (f" — {'; '.join(said)}" if said else ""))
        lines.append("")
    lines.append(f"To go back to a version that is good, choose it on the dashboard under *Standards*, or move the tag `v2`. [The run]({github.WEB}/{here}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}).")
    return "\n".join(lines)


def main(argv: list[str], sleep=time.sleep) -> int:
    here, root = os.environ["GITHUB_REPOSITORY"], Path.cwd()
    repos = [r for r in canary.users(here) if not argv or r["full_name"] in argv]

    def one(repo: dict) -> tuple[dict, dict, bool]:
        called_ = "a private repository" if repo["private"] else repo["full_name"]
        try:
            ours, why = judge(root, here, repo, sleep)
        except (github.Error, KeyError, ValueError) as e:
            print(f"{called_}: it could not be told whose its night was: {type(e).__name__ if repo['private'] else e}", flush=True)
            return repo, {}, False
        print(f"{called_}: {why}", flush=True)
        return repo, ours, True
    with ThreadPoolExecutor(canary.AT_ONCE) as pool:
        got = list(pool.map(one, repos))
    found = [(repo, ours) for repo, ours, _ in got if ours]
    if found or all(ok for *_, ok in got):  # (what is not known does not close it)
        # This repository's own token writes here, not the one that can write everywhere.
        os.environ["GH_TOKEN"] = os.environ.get("OWN_TOKEN") or os.environ.get("GH_TOKEN", "")
        github.upsert_issue(here, MARK, TITLE, text(root, here, found))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
