"""One run's report (ARCHITECTURE.md § The report): every failure once, for an agent to fix all of them in one
push. From the jobs' records it makes the run record, `failures.json`, the pull request's comment, the
annotations and the gate's answer."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from . import coverage, history, job, record

MARK = "<!-- standards:report -->"
SHOWN = 25            # failures written out in the comment; the rest are counted and in failures.json
COMMENT = 60_000      # GitHub takes 65,536 characters


SECOND = "standards-job-again-"  # the results of the second round, where they do not take the first one's place


def gather(folder: Path) -> list[dict]:
    """The records of the run's jobs. A job run again on a new runner writes over its first record; where only
    its doubtful tests ran again, what they did there goes into it."""
    found: dict[str, dict] = {}
    for p in sorted(folder.rglob("*.json"), key=lambda p: (SECOND in str(p), p.stat().st_mtime)):
        try:
            d = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and "tests" in d and "steps" in d:
            found[d["id"]] = job.settle(found[d["id"]], d) if d.get("only") and d["id"] in found else d
    return list(found.values())


def assemble(plan: dict, jobs: list[dict], about: dict, held: set[str] = frozenset()) -> dict:
    """The run record. A planned job without a record never reported: standards' failure, not a pass.
    `held` is the quarantined tests (`suite::id`): their failures are said and do not block."""
    have = {j["id"] for j in jobs}
    jobs = list(jobs)
    for j in plan["jobs"]:
        if j["id"] not in have:
            jobs.append({"id": j["id"], "suite": j["suite"], "tier": j["tier"], "runner_seconds": 0, "queue_seconds": 0, "tests": [],
                         "steps": [{"name": "the job reported nothing", "owner": "standards", "seconds": 0, "ok": False}]})
    for j in jobs:
        for t in j["tests"]:
            if t["verdict"] in ("failed", "timed-out", "flaky") and f"{j['suite']}::{t.get('id')}" in held:
                t["failed_quarantined"] = t["verdict"] != "flaky"
                t["verdict"] = "quarantined"
    out = {"version": record.RECORD_VERSION, **about, "mode": plan["mode"], "outcome": "passed", "jobs": sorted(jobs, key=lambda j: (j["tier"], j["id"]))}
    out["outcome"] = record.outcome(out)
    return out


def times(jobs: list[dict], ran: list[dict], started: str) -> None:
    """How long each job waited for its machine, and when it had answered, from GitHub's own list of the
    run's jobs. A job run again counts as it ended last."""
    def at(text: str) -> datetime:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))

    by = {}
    for g in ran:
        m = re.search(r"(?:^| / )(?:again \()?([^/()]+?)\)?$", g.get("name") or "")
        if m and g.get("started_at") and g.get("completed_at"):
            by[m[1]] = g
    for j in jobs:
        g = by.get(j.get("runner") or j["id"])
        if g:
            j["queue_seconds"] = max(0, round((at(g["started_at"]) - at(g.get("created_at") or g["started_at"])).total_seconds()))
            j["ended_seconds"] = max(0, round((at(g["completed_at"]) - at(started)).total_seconds()))


ISSUE = "<!-- standards:issue {mode} -->"
TITLES = {"main": "CI fails on the default branch", "nightly": "The nightly CI run fails", "release": "A release failed"}


def issue(run: dict, url: str) -> tuple[str, str, str | None] | None:
    """For a run no pull request shows: (the mark of its issue, its title, its text), with None for the
    text when what failed before passes again. One issue for each kind of run, changed in place. None
    for a run that says nothing: a pull request's, and one that waits for standards."""
    if run["mode"] not in TITLES or run["outcome"] == "pending":
        return None
    mark = ISSUE.format(mode=run["mode"])
    if run["outcome"] == "passed":
        return mark, TITLES[run["mode"]], None
    return mark, TITLES[run["mode"]], f"{mark}\n" + comment(run, url).removeprefix(MARK + "\n") + "\n<sub>Closed by itself when the next run of this kind passes.</sub>"


def failures(run: dict) -> list[dict]:
    return [{"suite": j["suite"], "job": j["id"], **{k: t.get(k) for k in ("name", "id", "file", "line", "message", "output", "command", "verdict")}}
            for j in run["jobs"] for t in j["tests"] if t["verdict"] in ("failed", "timed-out")]


def _some(run: dict, verdict: str) -> list[dict]:
    return [{"suite": j["suite"], **t} for j in run["jobs"] for t in j["tests"] if t["verdict"] == verdict]


def broken(run: dict) -> list[dict]:
    return [{"job": j["id"], **s} for j in run["jobs"] for s in j["steps"] if not s["ok"]]


def _count(run: dict) -> str:
    tests = [t for j in run["jobs"] for t in j["tests"] if t["verdict"] != "skipped"]
    return f"{len(tests):,} checks and tests in {len(run['jobs'])} jobs"


def fence(text: str) -> str:
    ticks = "```"
    while ticks in text:
        ticks += "`"
    return f"{ticks}\n{text}\n{ticks}"


def comment(run: dict, url: str = "", since: dict | None = None) -> str:
    """The pull request's one comment, updated in place."""
    failed, flaky, held, infra = failures(run), _some(run, "flaky"), _some(run, "quarantined"), broken(run)
    head = {"passed": f"✅ **Passed**: {_count(run)}.",
            "failed": f"❌ **{len(failed)} failed** of {_count(run)}. Fix all of them, then push once.",
            "pending": f"⏳ **Nothing of this change failed**, but standards could not finish: {_count(run)} so far."}[run["outcome"]]
    out = [MARK, f"### standards · {head}", ""]
    for i, f in enumerate(failed[:SHOWN], 1):
        at = f"`{f['file']}{':' + str(f['line']) if f['line'] else ''}`" if f.get("file") else ""
        out.append(f"**{i}. {f['name']}**{' ran out of time' if f['verdict'] == 'timed-out' else ''} · {f['suite']}{' · ' + at if at else ''}")
        if f.get("message"):
            out.append("> " + f["message"].replace("\n", "\n> "))
        if f.get("command"):
            out.append(f"\nRun it alone: `{f['command']}`" if "`" not in f["command"] else f"\nRun it alone:\n{fence(f['command'])}")
        if f.get("output") and f["output"].strip() != (f.get("message") or "").strip():
            text = "\n".join(f["output"].splitlines()[-25:])[-2500:]
            out.append(f"\n<details><summary>Output</summary>\n\n{fence(text)}\n</details>")
        out.append("")
    if len(failed) > SHOWN:
        out.append(f"…and {len(failed) - SHOWN} more, in `failures.json` on the run (`standards why`).\n")
    if since and failed:
        out.append(f"Since the last green run ([`{since['commit'][:7]}`]({since.get('url', '')})): {since['commits']} commits, {since['files']} files.\n")
    lines = coverage.say(coverage.merge([j["changed_lines"] for j in run["jobs"] if j.get("changed_lines")]))
    if lines:
        out.append(lines + "\n")
    if flaky:
        out.append("<details><summary>⚠️ " + _plural(len(flaky), "flaky test") + ": failed, then passed by itself</summary>\n")
        out += [f"- {t['name']}: " + "; ".join((t.get("message") or "failed once").splitlines()) for t in flaky]
        out.append("</details>\n")
    if held:
        out.append("<details><summary>" + _plural(len(held), "quarantined test") + ", which do not block</summary>\n")
        out += [f"- {t['name']}" + (" failed again" if t.get("failed_quarantined") else "") for t in held]
        out.append("</details>\n")
    if infra:
        out.append("**Not this repository's to fix.** " + "; ".join(sorted({f"{s['name']} ({s['job']})" for s in infra})) + ". Standards tries these again by itself.\n")
    reused = {j["reused"]: 0 for j in run["jobs"] if j.get("reused")}
    if reused:
        n = len({j["suite"] for j in run["jobs"] if j.get("reused")})
        out.append(f"<sub>{_plural(n, 'suite')} passed {'before' if run.get('mode') == 'release' else 'on the pull request'} with this very content (run {', '.join(reused)}) and did not run again.</sub>\n")
    out.append(f"<sub>{run['commit'][:7]}{f' · [run]({url})' if url else ''} · `standards wait` prints this as it happens</sub>")
    text = "\n".join(out)
    return text if len(text) <= COMMENT else text[: COMMENT - 200] + f"\n\n…cut: the whole report is `failures.json` on the [run]({url})."


ITEM = re.compile(r"^\*\*\d+\. (?P<name>.+?)\*\*(?: ran out of time)? · (?P<suite>[^·\n]+?)(?: · `(?P<file>[^`:]+)(?::(?P<line>\d+))?`)?\n(?P<rest>.*?)(?=^\*\*\d+\. |^…and |^Since the last|^<sub>|^<details><summary>(?:⚠️|\d)|\Z)", re.M | re.S)


def read(text: str) -> list[dict]:
    """The failures back out of a comment `comment` wrote."""
    out = []
    for m in ITEM.finditer(text):
        rest = m.group("rest")
        said = "\n".join(x[2:] for x in rest.splitlines() if x.startswith("> "))
        alone = re.search(r"^Run it alone: `([^\n]+)`$|^Run it alone:\n`{3,}\n(.+?)\n`{3,}", rest, re.M | re.S)
        output = re.search(r"<summary>Output</summary>\n\n(`{3,})\n(.*?)\n\1", rest, re.S)
        out.append({"name": m.group("name"), "suite": m.group("suite").strip(), "file": m.group("file"), "line": int(m.group("line")) if m.group("line") else None,
                    "message": said or None, "command": (alone.group(1) or alone.group(2)) if alone else None, "output": output.group(2) if output else None})
    return out


def _plural(n: int, what: str) -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


def softened(record: dict, held: set[str]) -> dict:
    """A job's record for its own annotations: what does not decide, or not yet, is a warning."""
    soft = {f"{record['suite']}::{i}" for i in record.get("doubt", [])} | held
    return {**record, "tests": [{**t, "verdict": "flaky"} if t["verdict"] in ("failed", "timed-out") and f"{record['suite']}::{t.get('id')}" in soft else t for t in record["tests"]]}


def annotations(jobs: list[dict]) -> list[str]:
    """GitHub's workflow commands: each failure on its line of the change."""
    def safe(v: object, prop: bool = False) -> str:
        s = str(v).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        return s.replace(":", "%3A").replace(",", "%2C") if prop else s
    out = []
    for j in jobs:
        for t in j["tests"]:
            level = {"failed": "error", "timed-out": "error", "flaky": "warning"}.get(t["verdict"])
            if level:
                where = (f"file={safe(t['file'], True)}," + (f"line={t['line']}," if t.get("line") else "")) if t.get("file") else ""
                text = (t.get("message") or "failed") + (f"\n{t['command']}" if t.get("command") else "")
                out.append(f"::{level} {where}title={safe(t['name'], True)}::{safe(text)}")
        for s in j["steps"]:
            if not s["ok"]:
                out.append(f"::warning title=standards%3A {safe(s['name'], True)} ({safe(j['id'], True)})::{safe((s.get('error') or 'failed')[-600:])}")
    return out
