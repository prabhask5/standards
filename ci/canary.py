#!/usr/bin/env python3
"""Every repository's own tests under this version of the pipeline, before the tag they call moves to it
(ARCHITECTURE.md § The canary).

    canary.py --newest COMMIT                     which commit is to be tried: the newest of main that passed here
    canary.py --sha COMMIT [--found FILE] [repository…]
    canary.py --sha COMMIT --tell FILE            what was found, in this repository's one issue for it

What a repository runs is worked out from everything that changed since the version it calls now (affects.py): the
suites that can feel it, or one part of every suite where all can. What is left out, and why, is in the run's summary.

Each repository that has something to run gets a branch for an hour: its default branch, with a ci.yml that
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
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import affects  # noqa: E402
from standards_ci import github, machine, uses  # noqa: E402

BRANCH = "standards/run-canary-"
NIGHT = "-night"  # what the branch of a failed night ends with (blame.py)
ASKS = 3  # a run that GitHub never started is asked for this often
LIMIT = 330 * 60  # a day with many pull requests leaves it few machines, and waiting is nobody's fault
RUNS = 20  # of a repository's default branch that are looked at for a green one
NOTHING = "the run left no record"
STARTS = "canary"  # the job of ci.yml that starts a trial, once a commit passed
HERE = Path(__file__).resolve().parent
MARK, TITLE = "<!-- standards:canary -->", "The newest version of standards is held back"
AT_ONCE = 3  # repositories, whatever the machines: more only while none of their jobs waits for one
GIVES_WAY = 60 * 60  # it lets others go first for so long in all, and then no more
LOOKED = 12  # runs of a repository that are asked what its suites use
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
{part}      standards-ref: {sha}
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
    asked: int = 1  # how often GitHub was asked for it


@dataclass
class Choice:
    """What of one repository is run, and why."""

    run: dict[str, str] = field(default_factory=dict)  # suite: why
    left: list[str] = field(default_factory=list)  # the suites the change cannot matter to
    all: str = ""  # why every suite is run, one part of each

    @property
    def suites(self) -> str:
        return "" if self.all else ",".join(sorted(self.run))


def newest(here: str, sha: str) -> str:
    """The newest commit of main that passed here, or `sha` where none is newer: one trial then covers every merge until
    now. That a commit passed is what the job that starts trials says (ci.yml)."""
    try:
        since = github.get(f"repos/{here}/compare/{sha}...main")
        for c in reversed(since["commits"] if since["status"] == "ahead" else []):
            if any(r["conclusion"] == "success" for r in github.get(f"repos/{here}/commits/{c['sha']}/check-runs", check_name=STARTS, filter="latest")["check_runs"]):
                return c["sha"]
    except (github.Error, KeyError) as e:
        print(f"Whether main has a newer one is not known: {e}", file=sys.stderr)
    return sha


def merges(old: str, sha: str) -> list[tuple[str, str]]:
    """The merges since the version that is called now which changed what runs in a repository, the newest first."""
    log = subprocess.run(["git", "log", "--first-parent", "--format=%H%x00%s", f"{old}..{sha}"], capture_output=True, text=True).stdout
    out = []
    for line in log.splitlines():
        commit, _, title = line.partition("\0")
        files = subprocess.run(["git", "diff", "--name-only", f"{commit}^", commit], capture_output=True, text=True).stdout
        if any(affects.PIPELINE.match(f) for f in files.splitlines()):
            out.append((commit, title))
    return out


def lately(name: str, base: str) -> affects.Seen:
    """What its suites ran of standards, by the records of its last runs: of its default branch, and of trials."""
    records = []
    try:
        for run in github.get(f"repos/{name}/actions/workflows/ci.yml/runs", status="completed", per_page=100)["workflow_runs"]:
            branch = str(run.get("head_branch") or "")
            if (branch == base and run.get("event") != "pull_request" or branch.startswith(BRANCH)) and run["conclusion"] in ("success", "failure") and not machine.is_one(run):
                said = record(name, run)
                records += [uses.unfold(said)] if said else []
                if len(records) == LOOKED:
                    break
    except (github.Error, KeyError, ValueError):
        pass  # what is not known is run
    return affects.seen(records)


def _alone() -> dict[str, str]:
    """The environment for what comes from a repository: nothing in it opens anything."""
    return {k: v for k, v in os.environ.items() if not k.startswith("STANDARDS_") and k not in ("GITHUB_OUTPUT", "GH_TOKEN", "GITHUB_TOKEN", "GITHUB_REPOSITORY")}


def clone(name: str, root: Path, commit: str = "HEAD") -> bool:
    """The files of a repository at one commit; of its default branch unless one is named."""
    secret = base64.b64encode(f"x-access-token:{github.token()}".encode()).decode()
    env = {**_alone(), "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"http.{github.WEB}/.extraheader", "GIT_CONFIG_VALUE_0": f"Authorization: Basic {secret}"}
    git = lambda *args: not subprocess.run(["git", *args], env=env, capture_output=True).returncode  # noqa: E731
    git("init", "-q", str(root))
    return any(git("-C", str(root), "fetch", "-q", "--depth", "1", f"{github.WEB}/{name}", commit) for _ in range(3)) and git("-C", str(root), "checkout", "-q", "FETCH_HEAD")


@dataclass
class Plan:
    """The suites of a repository as this version plans them, each with a job of it, and those the version before plans
    in another way."""

    suites: dict[str, dict]
    differs: set[str] = field(default_factory=set)


def planned(repo: dict, before: Path | None = None) -> Plan | None:
    """How a repository is planned by this version, and by the one in the folder `before`; None where this one makes no
    plan. This is done for every repository each time, also for one of which nothing is run."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        if not clone(repo["full_name"], root):
            return None

        def by(standards: Path) -> dict[str, list[dict]] | None:
            out = Path(tmp) / "plan.json"
            made = subprocess.run([sys.executable, str(standards / "ci/standards.py"), "plan", "--mode", "canary", "--standard", str(standards / "standard.toml"), "--out", str(out)], cwd=root, env=_alone(), capture_output=True)
            if made.returncode:
                return None
            jobs: dict[str, list[dict]] = {}
            for j in json.loads(out.read_text())["jobs"]:
                jobs.setdefault(j["suite"], []).append(j)
            return jobs

        now = by(HERE.parent)
        then = by(before) if before and now is not None else None
        return None if now is None else Plan({n: j[0] for n, j in now.items()}, {n for n in now if before and (then is None or now[n] != then.get(n))})


def look(repos: list[dict], root: Path | None = None, old: str = "") -> tuple[dict[str, Plan | None], dict[str, affects.Seen]]:
    """How each repository is planned, also beside the version `old`, and what its suites ran of standards lately."""
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(6) as pool:
        before = Path(tmp) / "before" if old and not subprocess.run(["git", "worktree", "add", "-q", "--detach", str(Path(tmp) / "before"), old], cwd=root, capture_output=True).returncode else None
        try:
            plans = dict(zip([r["full_name"] for r in repos], pool.map(lambda r: planned(r, before), repos)))
        finally:
            if before:
                subprocess.run(["git", "worktree", "remove", "--force", str(before)], cwd=root, capture_output=True)
        return plans, dict(zip(plans, pool.map(lambda r: lately(r["full_name"], r["default_branch"]), repos)))


def felt(root: Path, old: str, sha: str, plans: dict[str, Plan | None], known: dict[str, affects.Seen]) -> dict[str, Choice]:
    """What of them a change can matter to."""
    trial = affects.Trial(root, old, sha, list(known.values()))
    out = {}
    for name, plan in plans.items():
        if plan is None:
            out[name] = Choice(all="this version could not plan it here")
            continue
        run, all_ = trial.suites(plan.suites, known[name], plan.differs)
        out[name] = Choice(run, sorted(set(plan.suites) - set(run)), all_)
    return out


def choose(root: Path, old: str, sha: str, repos: list[dict]) -> tuple[dict[str, Choice], dict[str, affects.Seen]]:
    plans, known = look(repos, root, old)
    return felt(root, old, sha, plans, known), known


def replay(root: Path, since: str, sha: str, repos: list[dict]) -> None:
    """What a trial of each merge since a day would have run by itself, as things are known today: a line of JSON for each,
    the oldest first. It starts nothing. (A suite is compared with the version before the merge
    alone, and how that one planned a repository is not asked.)"""
    plans, known = look(repos)
    named = {r["full_name"]: "a private repository" if r["private"] else r["full_name"] for r in repos}
    log = subprocess.run(["git", "log", "--first-parent", "--reverse", f"--since={since}", "--format=%H%x00%s", sha], cwd=root, capture_output=True, text=True).stdout
    for commit, _, title in (line.partition("\0") for line in log.splitlines()):
        before = {n: replace(s, version=dict.fromkeys(s.version, f"{commit}^")) for n, s in known.items()}
        said = {}
        if affects.Change(root, f"{commit}^", commit).any:
            for name, c in felt(root, f"{commit}^", commit, plans, before).items():
                hidden = named[name] != name
                said[named[name]] = {"all": c.all, "run": len(c.run) if hidden else c.run, "left": len(c.left) if hidden else c.left}
        print(json.dumps({"commit": commit, "title": title, "tried": said}), flush=True)


def summary(repos: list[dict], choices: dict[str, Choice], covered: list[tuple[str, str]]) -> str:
    """For the run's page on GitHub. (A private repository is not named; what its suites are called is its own, too.)"""
    lines = ["### What is tried", "", f"{len(covered)} merge{'' if len(covered) == 1 else 's'} since the version that is called now: " + "; ".join(t for _, t in covered), "", "| | Runs | Left out: nothing of what changed is used there |", "|---|---|---|"]
    for r in repos:
        c = choices[r["full_name"]]
        if c.all:
            ran, left = f"every suite, one part of each: {c.all}", ""
        elif r["private"]:
            ran, left = f"{len(c.run)} suites", f"{len(c.left)} suites"
        else:
            ran, left = "<br>".join(f"`{n}`: {w}" for n, w in sorted(c.run.items())) or "nothing", ", ".join(c.left)
        lines.append(f"| {'a private repository' if r['private'] else r['full_name']} | {ran} | {left} |")
    return "\n".join(lines) + "\n"


def likely(root: Path, covered: list[tuple[str, str]], known: dict[str, affects.Seen], failed: list[tuple[str, str]]) -> list[str]:
    """Which of the merges can be what a failed suite feels, where that is not all of them. `failed`: (repository, suite)."""
    if len(covered) < 2 or not failed:
        return []
    out = []
    for commit, _ in covered:
        one = affects.Trial(root, f"{commit}^", commit, list(known.values()))
        if any(one.change(one.old).everything or one.change(one.old).once or suite not in known[name].uses or one.change(one.old).reach(one.steady, one.used) & (known[name].uses[suite] | known[name].stages) for name, suite in failed):
            out.append(commit)
    return out if len(out) < len(covered) else []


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
    for repo in github.owned():
        if repo["archived"] or repo["fork"] or repo["full_name"] == here:
            continue
        try:
            text = base64.b64decode(github.get(f"repos/{repo['full_name']}/contents/.github/workflows/ci.yml")["content"]).decode()
        except github.Error:
            continue
        if f"{here}/.github/workflows/standards.yml" in text:
            found.append(repo)
    return found


def start(name: str, base: str, here: str, sha: str, suites: str = "", part: str = "", commit: str = "") -> tuple[str, str]:
    """The branch, whose push starts the run: of every suite, or of those named. With a `part` a suite that is split has only that
    one. It is made from the default branch, or from a `commit` of it, whose suites then run as somebody asked for them, what is
    left to the night too (blame.py). Returns the commit it is at, and the one it was made from."""
    branch, at = f"{BRANCH}{sha[:10]}{NIGHT if commit else ''}", f"repos/{name}/git"
    head = commit or github.get(f"{at}/ref/heads/{base}")["object"]["sha"]
    tree = github.call("POST", f"{at}/trees", {"base_tree": github.get(f"{at}/commits/{head}")["tree"]["sha"], "tree": [
        {"path": ".github/workflows/ci.yml", "mode": "100644", "type": "blob", "content": CI.format(
            branch=branch, here=here, sha=sha, suites=suites, part="" if commit else f'      part: "{part}"\n')}]})["sha"]
    made = github.call("POST", f"{at}/commits", {"message": "Standards tries a version of itself", "tree": tree, "parents": [head]})["sha"]
    end(name, sha, NIGHT if commit else "")
    github.call("POST", f"{at}/refs", {"ref": f"refs/heads/{branch}", "sha": made})
    return made, head


def end(name: str, sha: str, tail: str = "") -> None:
    try:
        github.call("DELETE", f"repos/{name}/git/refs/heads/{BRANCH}{sha[:10]}{tail}")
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


def before(name: str, base: str, head: str, failed: dict[str, str]) -> set[str] | None:
    """Which of these fail there already, with the version it calls now: on the commit that was tried, or on its
    default branch as it is by now. What counts is the newest run that had their suite, a nightly too: a merge often has
    nothing left to run, and a suite can be red while every merge is green. None where that branch was not green in any of
    its last runs: a repository that is only being set up can show nothing of this version."""
    runs = github.get(f"repos/{name}/actions/workflows/ci.yml/runs", branch=base, status="completed", per_page=RUNS)["workflow_runs"]
    runs = [r for r in runs if not machine.is_one(r)]
    if not any(r["conclusion"] == "success" for r in runs):
        return None
    ended = [r for r in runs if r["conclusion"] in ("success", "failure")]
    out: set[str] = set()
    read: dict[int, dict | None] = {}
    for some in ([r for r in ended if r["head_sha"] == head], ended):
        asked = set(failed) - out
        for run in some:
            if not asked:
                break
            if run["id"] not in read:
                read[run["id"]] = record(name, run)
            if said := read[run["id"]]:
                out |= asked & bad(said).keys()
                had = {j["suite"] for j in said["jobs"]}
                asked = {k for k in asked if k.partition(":")[0] not in had}
    return out


def verdict(name: str, base: str, run: dict, head: str) -> dict[str, str] | None:
    """What fails with this version and not with the one it calls, or None where nothing can be said of it."""
    if run["conclusion"] == "success":
        return {}
    said = record(name, run)
    failed = bad(said) if said else {NOTHING: f"it ended as {run['conclusion']}"}
    known = before(name, base, head, failed)
    return None if known is None else {k: v for k, v in failed.items() if k not in known}


def suites(found: dict[str, str]) -> str:
    """The suites of what failed, as the pipeline takes them; nothing, which is all of them, where that is not known."""
    return "" if NOTHING in found else ",".join(sorted({k.partition(":")[0] for k in found}))


def tell(here: str, sha: str, found: dict) -> None:
    """Holding a version back is no failure of this repository's `main`, so it is said in an issue, which closes
    when a version passes."""
    if not found:
        return github.upsert_issue(here, MARK, TITLE, None)
    web = f"{github.WEB}/{here}"
    perhaps = found.get("likely", [])
    tried = "\n".join(f"- {t} ([`{c[:7]}`]({web}/commit/{c}))" + (" **It may be this one**: what failed uses what it changed." if [c] == perhaps else " May be this one: what failed uses what it changed." if c in perhaps else "") for c, t in found["merges"])
    said = "\n".join(found["found"])[:50_000]
    github.upsert_issue(here, MARK, TITLE, f"{MARK}\n`{sha[:7]}` was not found to be as good as the version the repositories call now. "
                        f"The tag stays where it is, and nothing changes for them. The next merge is tried together with these.\n\n```\n{said}\n```\n\nTried together, the newest first:\n\n{tried}\n\n"
                        f"[The run]({web}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}). <sub>Closed by itself when a version passes.</sub>")


def main(argv: list[str], sleep=time.sleep) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sha", default="")
    ap.add_argument("--newest", metavar="COMMIT", help="say which commit is to be tried: this one, or a newer one of main that passed")
    ap.add_argument("--always", action="store_true", help="every suite, one part of each, whatever changed")
    ap.add_argument("--replay", metavar="DAY", help="say what a trial of each merge since then would have run, and run nothing")
    ap.add_argument("--found", metavar="FILE", help="where what holds the version back is written")
    ap.add_argument("--tell", metavar="FILE", help="say what that file has, or that there is nothing, in the issue")
    ap.add_argument("--broke", action="store_true", help="with --tell: the trial itself failed")
    ap.add_argument("only", nargs="*")
    args = ap.parse_args(argv)
    here = os.environ["GITHUB_REPOSITORY"]
    if args.newest:
        print(newest(here, args.newest))
        return 0
    if args.tell:
        found = json.loads(Path(args.tell).read_text()) if os.path.isfile(args.tell) else {}
        tell(here, args.sha, found or args.broke and {"found": ["It could not be tried: the run says why. It is tried again with the next merge, and at night."], "merges": merges("v2", args.sha)} or {})
        return 0
    root = Path.cwd()
    if args.replay:
        replay(root, args.replay, args.sha or "HEAD", [r for r in users(here) if not args.only or r["full_name"] in args.only])
        return 0
    if not args.always and not affects.Change(root, "v2", args.sha).any:
        print("The pipeline is as it was: there is nothing to try.")
        return 0
    repos = [r for r in users(here) if not args.only or r["full_name"] in args.only]
    choices, known = ({r["full_name"]: Choice(all="asked for") for r in repos}, {}) if args.always else choose(root, "v2", args.sha, repos)
    covered = merges("v2", args.sha)
    text = summary(repos, choices, covered)
    print(text, flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(text)
    part = str(int(args.sha[:8], 16))  # another part of a split suite for each version
    tried = [r for r in repos if choices[r["full_name"]].all or choices[r["full_name"]].run]
    failed: list[tuple[str, str]] = []
    # The one that takes longest begins first, so that nothing is left to wait for alone at the end.
    later, broken, began = sorted(tried, key=takes, reverse=True), [], time.monotonic()
    waiting: dict[str, Try] = {}
    everywhere = [here, *(r["full_name"] for r in repos)]
    gave, held, looked = 0.0, False, began  # how long it has given way, and whether it does since it last looked
    try:
        print(f"{len(tried)} repositories, {AT_ONCE} at a time and more while there are machines", flush=True)
        while (waiting or later) and time.monotonic() - began < LIMIT:
            # Whoever has a job without a machine goes first, for an hour in all: on a day that never ends
            # being busy a trial would run out of time, and the next one after it.
            last, looked = looked, time.monotonic()
            gave += looked - last if held else 0
            now = 0 if not later else AT_ONCE - len(waiting) if len(waiting) < AT_ONCE else int(not any(t.waits for t in waiting.values()))
            held = now > 0 and gave < GIVES_WAY and others_wait(everywhere)
            if held:
                now = 0
            for r in later[:now]:
                later.remove(r)
                c = choices[r["full_name"]]
                waiting[r["full_name"]] = Try(r, *start(r["full_name"], r["default_branch"], here, args.sha, c.suites, part if c.all else ""))
            sleep(60)
            for name, t in list(waiting.items()):
                hidden, base = t.repo["private"], t.repo["default_branch"]
                called = "a private repository" if hidden else name
                try:
                    runs = github.get(f"repos/{name}/actions/runs", head_sha=t.commit)["workflow_runs"]
                    none = not runs and time.monotonic() - t.since > 1200
                    if none and before(name, base, t.head, {}) is not None:
                        if t.asked < ASKS:  # (on a bad day GitHub loses a push, which says nothing of this version)
                            print(f"{called}: GitHub started no run in 20 minutes; it is asked again", flush=True)
                            waiting[name] = Try(t.repo, *start(name, base, here, args.sha, (suites(t.first) if t.first else "") or choices[name].suites, part if choices[name].all else ""), first=t.first, asked=t.asked + 1)
                            continue
                        raise github.Error(404, f"GitHub started no run in 20 minutes, {ASKS} times")
                    if not none and (not runs or runs[0]["status"] != "completed"):
                        t.waits = not runs or waits(name, runs[0])
                        continue
                    # (Where GitHub starts none and never ran anything green, somebody is setting a repository up.)
                    found = None if none else verdict(name, base, runs[0], t.head)
                    if found and t.first is None:
                        # A test that now and then fails must not look like this version's fault: only its suites, once more.
                        print(f"{called}: {len(found)} failed; run once more" + ("" if hidden else ": " + "; ".join(found)), flush=True)
                        waiting[name] = Try(t.repo, *start(name, base, here, args.sha, suites(found) or choices[name].suites, part if choices[name].all else ""), first=found)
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
                failed += [(name, k.partition(":")[0]) for k in found or {} if k != NOTHING]
                end(name, args.sha)
                del waiting[name]
        broken += [f"{'a private repository' if r['private'] else r['full_name']}: not done after {LIMIT // 60} minutes" for r in [t.repo for t in waiting.values()] + later]
    finally:
        for name in waiting:
            end(name, args.sha)
    if args.found and broken:
        Path(args.found).write_text(json.dumps({"found": broken, "merges": covered, "likely": likely(root, covered, known, failed)}))
    print("\n".join(broken) or f"The tests of {len(tried)} repositories say the same of this version as of the one they call.")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
