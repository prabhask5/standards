"""What is left of a failed night (ARCHITECTURE.md § After a failed night): which of its suites failed, which have
passed on newer code since, and which are to be tried now.

All of it stands in the nightly's issue, below what a person reads, so it needs GitHub and nothing else. A run of the
default branch and a check of a night bring it up to date as they end (`settle`), and say what is to be checked next."""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import changes, config, discover, github, history, merged, plan, report

MARK = report.ISSUE.format(mode="nightly")
STATE = re.compile(r"<!-- standards:night (\{.*\}) -->")
DETAIL = "<!-- standards:detail -->"
OURS = "passes with the standards of the last green night and fails with today's, on the same commit: standards' to mend, not this repository's"
TITLE = "Nightly fix: "  # what templates/ci.yml calls a check
WIDER = ("secrets", "cmake-lint", "fuzz", "go-fuzz")  # what does more at night than on main: a pass there proves nothing
SHOWN = 3  # of a suite's failed tests, in the issue
SOON_S = 20 * 60  # what may lie between a run that asks for a check and that check


def green(name: str, before: str) -> dict | None:
    """The last night that passed, of those that began before this moment."""
    runs = [r for event in ("schedule", "workflow_dispatch") for r in github.get(f"repos/{name}/actions/workflows/ci.yml/runs", event=event, status="success", per_page=100)["workflow_runs"]
            if (event == "schedule" or r.get("display_title") == "Nightly") and r["created_at"] < before]
    return max(runs, key=lambda r: r["created_at"], default=None)


def last_green(name: str) -> str | None:
    """The commit of the last night that passed: what a night's numbers are compared with. The commit before would let
    pass what an earlier merge of the same day made slower."""
    try:
        last = green(name, history.now()) if name else None
    except github.Error as e:
        print(f"The last green night is not known, so numbers are compared with the commit before: {e}")
        return None
    return last["head_sha"] if last else None


def unit(job_id: str) -> str:
    """A suite on a system, as `--suite` takes it, by the id of one of its jobs."""
    return merged.PART.sub("", job_id)


def units(record: dict) -> dict[str, list[dict]]:
    """A run's jobs, by suite and system. `restore-fedora` and `restore-fedora-2of3` are `restore@fedora`."""
    out: dict[str, list[dict]] = {}
    for j in record["jobs"]:
        name = unit(j["id"])
        on = name.removeprefix(j["suite"]).lstrip("-") if name.startswith(j["suite"] + "-") else ""
        out.setdefault(j["suite"] + (f"@{on}" if on else ""), []).append(j)
    return out


def _bad(jobs: list[dict]) -> list[dict]:
    return [t for j in jobs for t in j["tests"] if t["verdict"] in ("failed", "timed-out")]


def begin(record: dict, version: str = "") -> dict:
    """What a failed night leaves to prove: the suites that failed, and those standards could not finish."""
    left = {}
    for name, jobs in units(record).items():
        failed = _bad(jobs)
        if failed or not all(s["ok"] for j in jobs for s in j["steps"]):
            left[name] = {"run": record["run_id"], "tests": [t["name"][:200] for t in failed[:SHOWN]], "failed": len(failed)}
    return {"run": record["run_id"], "commit": record["commit"], "standards": version, "ended": record["ended"], "left": left, "fixed": {}, "gone": []}


def passed(jobs: list[dict]) -> bool:
    """Whether every part of a suite passed. One that has no test proves nothing."""
    parts = {}
    for j in jobs:
        m = merged.PART.search(j["id"])
        parts[int(m[1]) if m else 1] = int(m[2]) if m else 1
    whole = len(parts) == max(parts.values())
    return whole and any(j["tests"] for j in jobs) and all(all(s["ok"] for s in j["steps"]) and not _bad([j]) for j in jobs)


def prove(state: dict, record: dict, version: str, newer: bool, check: bool, not_there: frozenset | set = frozenset()) -> None:
    """Takes what passed in the run off the list. A pass counts on a commit that has the night's in its history
    (`newer`), or, in a check, with a newer standards: the same code with the same standards passing now is a flake.
    What of `not_there` passed on main did not do there what it does at night."""
    if not (newer or check and version and state.get("standards") and version != state["standards"]):
        return
    for name, jobs in units(record).items():
        if name in state["left"] and passed(jobs) and (check or name not in not_there):
            by = next((j["reused"] for j in jobs if j.get("reused")), record["run_id"])
            state["fixed"][name] = {"run": by, "commit": record["commit"]}
            del state["left"][name]


def exists(root: Path) -> dict[str, "config.Suite"]:
    """Every suite and system a night has here, by name."""
    out = {}
    for name, s in discover.suites(root, config.load(root)).items():
        for on in plan.systems(s, "nightly") if s.runner != "image" else plan.platforms(root, s, "nightly"):
            out[name + (f"@{on}" if on else "")] = s
    return out


def touched(root: Path, names: dict[str, str]) -> list[str]:
    """Which of these suites something that changed since can matter to: {name: the commit it was last tried on}."""
    cfg, have = config.load(root), exists(root)
    folders, files, out = {s.dir for s in have.values()}, {}, []
    for name, since in names.items():
        if since not in files:
            known = changes.git(root, "cat-file", "-t", since).strip() == "commit"  # (not after a force push: then all may)
            files[since] = [f for f in changes.git(root, "diff", "--name-only", since, "HEAD").split("\n") if f] if known else None
        if name in have and files[since] != [] and plan.touched(have[name], files[since], folders, cfg.iphone):
            out.append(name)
    return out


# ---- the issue ------------------------------------------------------------------------------------


def find(repo: str) -> tuple[dict | None, dict | None]:
    """The open issue of a failed night, and what stands in it."""
    i = github.marked(repo, MARK)
    return i, read(i["body"]) if i else None


def read(body: str) -> dict | None:
    m = STATE.search(body)
    try:
        got = json.loads(m[1]) if m else None
        return got if isinstance(got, dict) and isinstance(got.get("left"), dict) and isinstance(got.get("fixed"), dict) else None
    except ValueError:
        return None


def note(state: dict) -> str:
    return "\n<!-- standards:night " + json.dumps(state, separators=(",", ":")).replace(">", "\\u003e") + " -->"


def _run(repo: str, run: str) -> str:
    return f"[run]({github.WEB}/{repo}/actions/runs/{run})"


def body(repo: str, state: dict, detail: str) -> str:
    """The issue while something is left: what, what is fixed, and the report of what failed last."""
    lines = [MARK, f"### Still to pass after the nightly run of {state['ended'][:10]}", ""]
    for name, w in state["left"].items():
        n = w["failed"]
        what = f"{n} failed" if n else "could not be finished"
        whose = f". It {OURS}" if state.get("ours", {}).get(name, {}).get("whole") else ""
        lines.append(f"- {'◌' if whose else '❌'} **{name}**: {what} in this {_run(repo, w['run'])}{whose}" + "".join(f"\n  - {t}" for t in w["tests"]))
    lines += [f"- ✅ **{n}**: passed since, in this {_run(repo, w['run'])}" for n, w in state["fixed"].items()]
    lines += [f"- ◌ **{n}**: is no longer a suite of this repository" for n in state["gone"]]
    lines += ["", f"The nightly: {_run(repo, state['run'])}. A merge that can matter to what is left has it checked by itself, and this closes when all of it has passed.", ""]
    return "\n".join(lines) + (f"\n{DETAIL}\n{detail}" if detail else "") + note(state)


def fixed(repo: str, state: dict) -> str:
    """What is said as the issue is closed."""
    lines = ["**Nightly fixed.** Everything that failed has passed on newer code:", ""]
    lines += [f"- **{n}** in this {_run(repo, w['run'])}, at {w['commit'][:7]}" for n, w in state["fixed"].items()]
    lines += [f"- **{n}** is no longer a suite of this repository, so there is nothing left to prove for it" for n in state["gone"]]
    return "\n".join(lines)


# ---- as a run ends --------------------------------------------------------------------------------


def newer(repo: str, before: str, commit: str) -> bool:
    """Whether a commit has the other in its history, and is not the same."""
    return before != commit and github.get(f"repos/{repo}/compare/{before}...{commit}")["status"] == "ahead"


def checks(repo: str) -> list[dict]:
    """The checks of nights lately, the newest first."""
    runs = github.get(f"repos/{repo}/actions/workflows/ci.yml/runs", event="workflow_dispatch", per_page=50)["workflow_runs"]
    return [r for r in runs if (r.get("display_title") or "").startswith(TITLE)]


def going(repo: str, state: dict, now: str) -> dict | None:
    """The check that goes on or is about to begin, as {commit, suites}. Not all of them were asked for by a run and
    stand in the issue: the reconciler and the dashboard's button start some, and what those check is in their title."""
    asked, runs = state.get("check"), checks(repo)
    since = [r for r in runs if asked and r["created_at"] >= asked["at"]]
    if asked and not since and (history._day(now) - history._day(asked["at"])).total_seconds() < SOON_S:
        return asked
    one = next((r for r in runs if r["status"] != "completed"), None)
    if not one or since and one["id"] == since[-1]["id"]:
        return asked if one else None
    return {"commit": one["head_sha"], "suites": one["display_title"].removeprefix(TITLE).split(", ")}


def busy(repo: str, branch: str, me: str) -> bool:
    """Whether another run of the default branch goes on: that one says it, as it ends, and may prove something first."""
    runs = github.get(f"repos/{repo}/actions/workflows/ci.yml/runs", event="push", branch=branch, per_page=20)["workflow_runs"]
    return any(str(r["id"]) != me and r["status"] != "completed" for r in runs)


def since(repo: str, branch: str, state: dict) -> list[dict]:
    """The records of the default branch's runs of newer commits that have ended, for a night that ended after them."""
    out = []
    for r in github.get(f"repos/{repo}/actions/workflows/ci.yml/runs", event="push", branch=branch, status="completed", per_page=30)["workflow_runs"]:
        if r["head_sha"] == state["commit"]:
            break
        try:
            got = merged._record(repo, r) if newer(repo, state["commit"], r["head_sha"]) else None
        except github.Error:
            got = None
        if got and got["mode"] == "main":
            out.append(got)
    return out[::-1]


def settle(repo: str, record: dict, version: str, root: Path, branch: str, of: str = "", detail: str = "") -> dict | None:
    """Brings the issue up to date as a run ends, and answers what the run's record keeps:
    {of, left, fixed, gone, next}. `of` is the night a check was started for; `root` is a checkout of the default branch
    as it is now. None where no night has failed, or a newer night has taken this one's place."""
    issue, state = find(repo)
    check, night = bool(of), record["mode"] == "nightly"
    if issue and not state:  # an issue from before it had this
        m = re.search(r"/actions/runs/(\d+)", issue["body"])
        got = _by_id(repo, of or (m[1] if m else ""))
        state = begin(got) if got else None
    if not issue or not state or check and str(state["run"]) != of:
        return None
    head, have = changes.git(root, "rev-parse", "HEAD").strip(), exists(root)
    wide = {n for n, s in have.items() if s.runner in WIDER}
    if night:
        for r in since(repo, branch, state) if head != state["commit"] else ():
            prove(state, r, "", True, False, wide)
    else:
        prove(state, record, version, newer(repo, state["commit"], record["commit"]), check, wide)
    if check:
        state.pop("check", None)
        state["held"] = record["run_id"] if record["outcome"] == "pending" else ""
        if version and version != state["standards"]:  # (what was said of the version before says nothing of this one)
            state.pop("ours", None)
            state["standards"] = version
        for name, jobs in units(record).items():
            if name in state["left"] and record["outcome"] != "pending" and _bad(jobs):
                bad = _bad(jobs)
                state["left"][name] = {"run": record["run_id"], "tests": [t["name"][:200] for t in bad[:SHOWN]], "failed": len(bad), "tried": record["commit"]}
    state["gone"] = sorted({*state["gone"], *(n for n in state["left"] if n not in have)})
    state["left"] = {n: w for n, w in state["left"].items() if n in have}
    out = {"of": str(state["run"]), "left": list(state["left"]), "fixed": state["fixed"], "gone": state["gone"], "next": []}
    if not state["left"]:
        github.close_issue(repo, issue["number"], fixed(repo, state))
        return out
    # (A check starts none: what was merged meanwhile has a run of its own that does, and what standards could not finish
    # is tried again later, not at once for ever, by the dashboard or else by the reconciler.)
    if not check and head != state["commit"] and not busy(repo, branch, record["run_id"]):
        asked = going(repo, state, record["ended"])
        # What is being checked already is left alone, unless something was merged since that can matter to it.
        base = {n: asked["commit"] if asked and n in asked["suites"] else w.get("tried") or state["commit"] for n, w in state["left"].items()}
        out["next"] = touched(root, base)
        if out["next"] and asked:  # the newer check takes the place of that one, with all it had to prove
            out["next"] = [n for n in state["left"] if n in out["next"] or n in asked["suites"]]
        if out["next"]:
            state["check"] = {"at": history.now(), "commit": head, "suites": out["next"]}
    old = issue["body"].partition(DETAIL)[2] if DETAIL in issue["body"] else issue["body"].removeprefix(MARK)
    detail = detail or STATE.sub("", old).strip()
    text = body(repo, state, detail)
    github.call("PATCH", f"repos/{repo}/issues/{issue['number']}", {"body": text if len(text) < 65_000 else body(repo, state, "")})
    return out


def _by_id(repo: str, run: str) -> dict | None:
    try:
        return merged._record(repo, github.get(f"repos/{repo}/actions/runs/{run}")) if run else None
    except (github.Error, KeyError, ValueError):
        return None
