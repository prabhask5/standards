#!/usr/bin/env python3
"""`standards`, version 2: the one program for CI and local runs (docs/v2/spec.md § 4).

On a developer's machine or an agent's:

    standards check [--all]            before a push: format, lint and the tests the change can affect
    standards wait [--now] [SHA]       after a push: every failure of its CI run, as each job ends
    standards why RUN                  the failures of any run (its number or its address)
    standards run SUITE [TEST …]       one suite, or some of its tests, as CI runs it
    standards suites                   the repository's suites, and what is wrong in tests/ci.toml

In CI, called by .github/workflows/v2.yml: `plan`, `job`, `report`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from standards_v2 import backends, changes, config, discover, github, history, job, report, runner, wait  # noqa: E402
from standards_v2 import plan as planner  # noqa: E402

CHECK_LIMIT = 150  # seconds a suite may take in `check`: it is for the minute before a push


def root_of(path: str = ".") -> Path:
    top = changes.git(Path(path), "rev-parse", "--show-toplevel").strip()
    return Path(top or path)


def suites_of(root: Path):
    return discover.suites(root, config.load(root))


# ---- local ----------------------------------------------------------------------------------------


def cmd_suites(args) -> int:
    for s in suites_of(root_of(args.root)).values():
        print(f"{s.name:<24} {s.runner or '-':<16} tier {planner.tier(s)}  {'declared' if s.declared else 'found'}{'' if s.dir == '.' else '  in ' + s.dir}")
    return 0


def _say(record: dict, seconds: float) -> None:
    state = job.state(record)
    ran = [t for t in record["tests"] if t["verdict"] != "skipped"]
    mark = {"passed": "✓", "failed": "✗", "broken": "!"}[state]
    print(f"{mark} {record['suite']}: {len(ran)} {'check' if len(ran) == 1 else 'checks'}, {seconds:.0f} s", flush=True)


def _finish(records: list[dict]) -> int:
    run = {"jobs": records}
    failed, infra = report.failures(run), report.broken(run)
    if failed:
        print()
        for n, f in enumerate(failed, 1):
            print(wait.say(f, n))
    for s in infra:
        print(f"! {s['name']}: not checked here ({(s.get('error') or '').strip().splitlines()[-1] if s.get('error') else 'failed'}). CI checks it.")
    if failed:
        print(f"{len(failed)} failed.")
    return 1 if failed else 0


def cmd_check(args) -> int:
    root = root_of(args.root)
    base = changes.base(root)
    changed = None if args.all else changes.files(root, base)
    if changed == []:
        print("Nothing changed since main.")
        return 0
    known = suites_of(root)
    todo = [j for j in planner.plan(root, "pr", changed=changed)["jobs"] if j["tier"] == 1]
    out, records = job.scratch(), []
    os.environ.setdefault("STANDARDS_BASE", base or "")
    for j in todo:
        suite = known[j["suite"]]
        needs = {"cargo-deny": "cargo-deny", "nextest": "cargo-nextest", "secrets": "go"}.get(suite.runner)
        if needs and not shutil.which(needs):
            print(f"- {suite.name}: skipped, {needs} is not installed here. CI runs it.")
            continue
        started = time.monotonic()
        related = [f for f in changed if not planner.PROSE.search(f)] if changed is not None and suite.runner not in planner.QUICK else None
        r = job.run(root, {**j, "shard": [1, 1]}, suite, out, install=False, limit=args.limit, related=related)
        for t in r["tests"]:
            if t["verdict"] == "timed-out" or (t.get("message") or "").startswith("the file did not run"):
                t["message"] = f"{t.get('message') or 'ran out of time'} (`standards check` gives a suite {args.limit} s)"
        _say(r, time.monotonic() - started)
        records.append(r)
    return _finish(records)


def cmd_run(args) -> int:
    root = root_of(args.root)
    suite = suites_of(root).get(args.suite)
    if not suite:
        print(f"No suite named {args.suite}. `standards suites` lists them.", file=sys.stderr)
        return 2
    started = time.monotonic()
    r = job.run(root, {"id": suite.name, "tier": planner.tier(suite)}, suite, job.scratch(), install=args.install, only=args.tests or None, limit=args.limit)
    _say(r, time.monotonic() - started)
    code = _finish([r])
    return code or (job.FRAMEWORK if job.state(r) == "broken" else 0)


def cmd_wait(args) -> int:
    return wait.follow(root_of(args.root), args.sha, now=args.now)


def cmd_why(args) -> int:
    m = re.search(r"(?:github\.com/([^/]+/[^/]+)/actions/runs/)?(\d+)", args.run)
    if not m:
        print("Which run? Its number, or its address on GitHub.", file=sys.stderr)
        return 2
    repo = m.group(1) or github.here(root_of(args.root))
    run = github.get(f"repos/{repo}/actions/runs/{m.group(2)}")
    seen: set[int] = set()
    try:
        failed = report.failures({"jobs": wait.records(repo, run["id"], seen)})
    except github.Error as e:
        if e.status:
            raise
        failed = wait.from_comment(repo, run["head_sha"])
    failed = failed or wait.noted(repo, run["head_sha"], set())
    print(f"{repo} {run['head_sha'][:7]}, {run['event']}: {run['conclusion'] or run['status']}  {run['html_url']}\n")
    for n, f in enumerate(failed, 1):
        print(wait.say(f, n))
    print(f"{len(failed)} failed." if failed else "Nothing of the repository's failed.")
    return 1 if failed else 0


# ---- CI -------------------------------------------------------------------------------------------


def _backends(path: str | None) -> dict | None:
    return tomllib.loads(Path(path).read_text()).get("ci", {}).get("backends") if path else None


def cmd_plan(args) -> int:
    root = Path(args.root)
    base = changes.base(root) if args.mode == "pr" else None
    changed = changes.files(root, base) if base else None
    past = history.load(Path(args.history) if args.history else None)
    p = planner.plan(root, args.mode, history.tests(past), _backends(args.standard), not args.untrusted, changed)
    if args.out:
        Path(args.out).write_text(json.dumps(p))
        with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a") as f:
            f.write(f"jobs={json.dumps(runner.matrix(root, p['jobs'], history.seconds(past)))}\n")
        print(f"{len(p['jobs'])} jobs: " + ", ".join(j["id"] for j in p["jobs"]))
        if p["not_touched"]:
            print("Not affected by this change: " + ", ".join(p["not_touched"]))
    else:
        print(json.dumps(p, indent=2))
    return 0


def cmd_job(args) -> int:
    root, plan = Path(args.root), json.loads(Path(args.plan).read_text())
    known, records = suites_of(root), []
    past = history.tests(history.load(Path(args.history) if args.history else None))
    done = {r["id"]: r for r in report.gather(Path(args.out))}
    for id_ in args.ids:
        if id_ in done and job.state(done[id_]) != "broken":  # this runner's try before this one had it
            records.append(done[id_])
            continue
        j = next(x for x in plan["jobs"] if x["id"] == id_)
        suite = known[j["suite"]]
        suite.whole_history = plan["mode"] in ("nightly", "release")
        own = {k.removeprefix(f"{suite.name}::"): v for k, v in past.items() if k.startswith(f"{suite.name}::")}
        if len(args.ids) > 1:
            print(f"::group::{id_}", flush=True)
        r = job.run(root, j, suite, Path(args.out), history=own)
        if len(args.ids) > 1:
            print("::endgroup::", flush=True)
        for line in report.annotations([r]):
            print(line)
        _say(r, r["runner_seconds"])
        records.append(r)
    _finish(records)
    states = {job.state(r) for r in records}
    if "broken" in states:
        with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a") as f:
            f.write("again=true\n")
    return 1 if "failed" in states else job.FRAMEWORK if "broken" in states else 0


def cmd_again(args) -> int:
    """The jobs that did not finish for standards' own reason, or never reported: the matrix of the
    second round, each on a new runner."""
    root, plan = Path(args.root), json.loads(Path(args.plan).read_text())
    states = {r["id"]: job.state(r) for r in report.gather(Path(args.results))}
    again = [j for j in plan["jobs"] if states.get(j["id"], "broken") == "broken"]
    with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a") as f:
        f.write(f"jobs={json.dumps(runner.matrix(root, again))}\nany={'true' if again else 'false'}\n")
    print("Tried again on a new runner: " + ", ".join(j["id"] for j in again) if again else "Every job finished.")
    return 0


def cmd_report(args) -> int:
    plan = json.loads(Path(args.plan).read_text())
    past = history.load(Path(args.history) if args.history else None)
    env = os.environ
    about = {"repository": env.get("GITHUB_REPOSITORY", ""), "run_id": env.get("GITHUB_RUN_ID", ""), "commit": args.commit or env.get("GITHUB_SHA", ""),
             "ref": env.get("GITHUB_REF", ""), "started": args.started or history.now(), "ended": history.now()}
    run = report.assemble(plan, report.gather(Path(args.results)), about, history.quarantined(past, plan.get("never_quarantine", [])))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "record.json").write_text(json.dumps(run))
    (out / "failures.json").write_text(json.dumps(report.failures(run), indent=2))
    if args.new_history:
        Path(args.new_history).write_text(json.dumps(history.update(past, run)))
    url = f"{env.get('GITHUB_SERVER_URL', 'https://github.com')}/{about['repository']}/actions/runs/{about['run_id']}"
    text = report.comment(run, url)
    if env.get("GITHUB_STEP_SUMMARY"):
        with open(env["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(text)
    if args.pull:
        try:
            github.upsert_comment(about["repository"], args.pull, report.MARK, text)
        except github.Error as e:  # a fork's token cannot write; the summary and the annotations still say it
            print(f"The pull request's comment was not written: {e}")
    for line in report.annotations(run["jobs"])[:10]:
        print(line)
    print(text if not args.pull else f"{run['outcome']}: {len(report.failures(run))} failed")
    return {"passed": 0, "failed": 1, "pending": job.FRAMEWORK}[run["outcome"]]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="standards", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=".", help=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="COMMAND")

    def add(name, work, help_=argparse.SUPPRESS):
        p = sub.add_parser(name, help=help_)
        p.set_defaults(work=work)
        return p

    c = add("check", cmd_check, "before a push: format, lint and the affected tests")
    c.add_argument("--all", action="store_true", help="everything of the first tier, not only what the change affects")
    c.add_argument("--limit", type=int, default=CHECK_LIMIT, help="seconds a suite may take")
    w = add("wait", cmd_wait, "after a push: every failure of its CI run, as each job ends")
    w.add_argument("sha", nargs="?")
    w.add_argument("--now", action="store_true", help="say what is known now and end")
    y = add("why", cmd_why, "the failures of any run")
    y.add_argument("run")
    r = add("run", cmd_run, "one suite as CI runs it")
    r.add_argument("suite")
    r.add_argument("tests", nargs="*")
    r.add_argument("--install", action="store_true", help="install what it needs, as CI does")
    r.add_argument("--limit", type=int)
    add("suites", cmd_suites, "the repository's suites")
    p = add("plan", cmd_plan)
    p.add_argument("--mode", required=True, choices=planner.MODES)
    for flag in ("--history", "--standard", "--out"):
        p.add_argument(flag)
    p.add_argument("--untrusted", action="store_true")
    j = add("job", cmd_job)
    j.add_argument("ids", nargs="+")
    j.add_argument("--plan", required=True)
    j.add_argument("--out", required=True)
    j.add_argument("--history")
    g = add("again", cmd_again)
    g.add_argument("--plan", required=True)
    g.add_argument("--results", required=True)
    q = add("report", cmd_report)
    for flag in ("--plan", "--results", "--out"):
        q.add_argument(flag, required=True)
    for flag in ("--history", "--new-history", "--commit", "--started"):
        q.add_argument(flag)
    q.add_argument("--pull", type=int)
    args = ap.parse_args(argv)
    try:
        return args.work(args)
    except (config.ConfigError, backends.BackendError) as e:
        for problem in str(e).splitlines():
            print(f"::error file={'tests/ci.toml' if isinstance(e, config.ConfigError) else 'standard.toml'}::{problem}", file=sys.stderr)
        return 2
    except github.Error as e:
        print(f"standards: {e}", file=sys.stderr)
        return job.FRAMEWORK


if __name__ == "__main__":
    sys.exit(main())
