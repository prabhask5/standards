#!/usr/bin/env python3
"""`standards`: the one program for CI and local runs.

On a developer's machine or an agent's:

    standards check [--all]            before a push: format, lint and the tests the change can affect
    standards wait [--now] [SHA]       after a push: every failure of its CI run, as each job ends
    standards why RUN                  the failures of any run (its number or its address)
    standards run SUITE [TEST …]       one suite, or some of its tests, as CI runs it (--on ci: on GitHub's machines)
    standards machine run -- COMMAND   any command on a machine of GitHub's that stays, with this checkout (--mac: a Mac)
    standards join                     hold this repository to the standard, from a checkout of it
    standards review [PART]            how many fresh agents review the change, and what to give each
    standards suites                   the repository's suites, and what is wrong in tests/ci.toml
    standards tidy [DIR]               remove build output nobody uses, below a folder
    standards agents setup|check       tell the agents of this computer how standards works
    standards setup [WHAT]             set it up in your GitHub account; then `dashboard`, `iphone`, `agents`, or a repository
    standards settings | undo N        what your repositories are held to, and a change taken back
    standards remove [REPOSITORY]      take one out, or all of it

In CI, called by .github/workflows/standards.yml: `plan`, `job`, `report`; by machine.yml: `on-machine`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from standards_ci import adapters, agents, backends, changes, config, coverage, desk, discover, github, hired, history, iphone, job, live, looks, machine, merged, mymac, night, providers, release, remote, report, review, runner, setup, signing, standard, tidy, uses, wait, worker  # noqa: E402
from standards_ci import plan as planner  # noqa: E402
from standards_ci.adapters import iphone as iphone_suites  # noqa: E402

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
    mark = {"passed": "✓", "failed": "✗", "doubt": "✗", "broken": "!"}[state]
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
    review.keep_out(root)
    base = changes.base(root)
    changed = None if args.all else changes.files(root, base)
    if changed == []:
        print("Nothing changed since main.")
        return 0
    known = suites_of(root)
    todo = [j for j in planner.plan(root, "pr", changed=changed)["jobs"] if j["tier"] == 1]
    out, records = job.scratch(), []
    lines = changes.lines(root, base) if args.cover and base else None
    os.environ.setdefault("STANDARDS_BASE", base or "")
    for j in todo:
        suite = known[j["suite"]]
        needs = {"cargo-deny": "cargo-deny", "nextest": "cargo-nextest", "secrets": "go"}.get(suite.runner)
        if needs and not shutil.which(needs):
            print(f"- {suite.name}: skipped, {needs} is not installed here. CI runs it.")
            continue
        started = time.monotonic()
        related = [f for f in changed if not planner.PROSE.search(f)] if changed is not None and suite.runner not in planner.QUICK else None
        r = job.run(root, {**j, "shard": [1, 1]}, suite, out, install=False, limit=args.limit, related=related, changed=lines)
        for t in r["tests"]:
            if t["verdict"] == "timed-out" or (t.get("message") or "").startswith("the file did not run"):
                t["message"] = f"{t.get('message') or 'ran out of time'} (`standards check` gives a suite {args.limit} s)"
        _say(r, time.monotonic() - started)
        records.append(r)
    code = _finish(records)
    shutil.rmtree(out, ignore_errors=True)
    freed = sum(n for _, _, n in tidy.tidy(root, idle=False))
    if freed > 50e6:
        print(f"{tidy.human(freed)} of build output from older versions removed.")
    if lines:
        print("\n" + (coverage.say(coverage.merge([r["changed_lines"] for r in records if r.get("changed_lines")])).replace("**", "")
                      or "What runs the changed lines could not be measured here."))
    return code


def cmd_run(args) -> int:
    root = root_of(args.root)
    suite = suites_of(root).get(args.suite)
    if not suite:
        print(f"No suite named {args.suite}. `standards suites` lists them.", file=sys.stderr)
        return 2
    if args.on == "ci":
        try:
            planner.plan(root, "one", one=args.suite + (f"@{args.system}" if args.system else ""))  # says what is wrong before anything is pushed
            return remote.run(root, args.suite, args.tests, args.system)
        except remote.Refused as e:
            print(f"standards: {e}", file=sys.stderr)
            return 2
    started, out = time.monotonic(), job.scratch()
    r = job.run(root, {"id": suite.name, "tier": planner.tier(suite)}, suite, out, install=args.install, only=args.tests or None, limit=args.limit)
    _say(r, time.monotonic() - started)
    code = _finish([r])
    shutil.rmtree(out, ignore_errors=True)
    return code or (job.FRAMEWORK if job.state(r) == "broken" else 0)


def cmd_wait(args) -> int:
    return wait.follow(root_of(args.root), args.sha, now=args.now)


def cmd_why(args) -> int:
    m = re.search(r"(?:github\.com/([^/]+/[^/]+)/actions/runs/)?(\d+)", args.run)
    if not m:
        print("Which run? Its number, or its address on GitHub.", file=sys.stderr)
        return 2
    repo, began = m.group(1) or github.here(root_of(args.root)), time.monotonic()
    tell = lambda text: print(text, file=sys.stderr, flush=True)
    tell(f"Asking GitHub about run {m.group(2)} of {repo} …")
    run = github.get(f"repos/{repo}/actions/runs/{m.group(2)}")
    seen: set[int] = set()
    try:
        failed = report.failures({"jobs": wait.records(repo, run["id"], seen, tell)})
    except github.Error as e:
        if e.status:
            raise
        tell("What the jobs left cannot be fetched from here: reading the pull request's comment instead …")
        failed = wait.from_comment(repo, run["head_sha"])
    if not failed and run["conclusion"] != "success":
        tell("No test failed in what is there: looking at each check …")
    failed = failed or wait.noted(repo, run["head_sha"], set())
    print(f"{repo} {run['head_sha'][:7]}, {run['event']}: {run['conclusion'] or run['status']}  {run['html_url']}\n")
    for n, f in enumerate(failed, 1):
        print(wait.say(f, n))
    tell(f"Read in {time.monotonic() - began:.0f} s")
    print(f"{len(failed)} failed." if failed else "Nothing of the repository's failed.")
    if not failed and run["conclusion"] == "failure":  # a step of the pipeline's own, publishing for one
        for j in github.every(f"repos/{repo}/actions/runs/{run['id']}/jobs", "jobs"):
            for s in j["steps"]:
                if s["conclusion"] == "failure":
                    print(f"The pipeline stopped in {j['name']}, at \"{s['name']}\": {j['html_url']}")
    return 1 if failed else 0


def cmd_review(args) -> int:
    root = root_of(args.root)
    base, head = changes.base(root), changes.git(root, "rev-parse", "HEAD").strip()
    why = review.due(root, base, head)
    if args.check:
        left = review.left(root, base, head)
        print("\n".join(f"Still due: {x}." for x in left) or "Nothing is due.")
        return wait.REVIEW if left else 0
    if not base or not why and not review.load(root):
        print("Too small a change for a review: nothing to do.")
        return 0
    if not why and not args.part:
        print("The review is done, and nothing is due: `standards wait` puts it on the pull request.")
        return 0
    review.keep_out(root, make=True)
    print(review.brief(root, base, head, args.part) if args.part else review.tells(root, base, head))
    return 0


def cmd_iphone(args) -> int:
    """An iPhone app of the repository (docs/iphone.md)."""
    if args.what == "setup":
        return setup.main("iphone", args.again)
    root = root_of(args.root)
    if args.what == "new":
        ask = lambda question, given, other: given or (input(f"{question} [{other}] ").strip() or other if sys.stdin.isatty() else other)
        name = ask("What stands under its icon?", args.name, root.name.replace("-", " ").title()[:30])
        colour = ask("The colour of its icon?", args.colour, "#2663eb")
        if not re.fullmatch(r"#?[0-9a-fA-F]{6}", colour):
            print(f"{colour} is not a colour like #2663eb.", file=sys.stderr)
            return 2
        toml = (root / "tests/ci.toml").read_text() if (root / "tests/ci.toml").is_file() else ""
        if "iphone" in tomllib.loads(toml) or (root / "ios").exists():
            print("This repository has an iPhone app already.", file=sys.stderr)
            return 2
        for f in iphone.new(root, name, args.id, colour, [w.strip().title() for w in args.with_.split(",") if w.strip()]):
            print(f"+ {f}")
        config.load(root)  # (says what is wrong with the name)
        print(f"\n{name} opens, keeps notes, has a demo and knows when it is old. Its pull request builds and tests it; `standards suites` says with what.")
    elif args.what == "open":
        return cmd_iphone_open(root, args)
    elif args.what in ("apps", "try", "send", "back"):
        pull = 0
        if getattr(args, "pull", ""):
            pull = int(args.pull.lstrip("#")) if args.pull.lstrip("#").isdigit() else 0
            if not pull:
                print("Which pull request? Its number.", file=sys.stderr)
                return 2
        return desk.guarded(lambda: desk.does(root, "app" if args.what == "apps" else args.what, pull=pull, version=getattr(args, "version", "")))
    elif args.what in ("people", "share", "link", "unshare"):
        apps = [a.strip() for a in getattr(args, "apps", "").split(",") if a.strip()]
        return desk.guarded(lambda: desk.does(root, args.what, name=getattr(args, "person", ""), apps=apps, note=getattr(args, "note", "")))
    elif args.what == "before":  # in CI, before anything of the repository runs
        print("Main's pictures are here." if looks.before(os.environ["GITHUB_REPOSITORY"], Path(args.to)) else "Main has no pictures yet.")
    elif args.what == "pictures":
        found = sorted(Path(args.results).rglob("pictures/pictures.json"), key=lambda p: report.SECOND in str(p))
        print(looks.post(os.environ["GITHUB_REPOSITORY"], found[-1].parent, args.pull, args.commit) if found else "No pictures were taken.")
    elif args.what == "give":
        jobs = report.gather(Path(args.results))
        about = sorted(Path(args.results).rglob("app/about.json"), key=lambda p: report.SECOND in str(p))
        if not about or not signing.there():
            print("There is no app to hand over.")
            return 0
        bad = sum(job.state(r) == "failed" for r in jobs)
        env = os.environ
        try:
            print(signing.give(about[-1].parent, args.commit, args.pull, env.get("TITLE", ""), env.get("BODY", ""), "All passed" if not bad else f"{bad} {'suite' if bad == 1 else 'suites'} failed"))
        except signing.Broken as e:
            print(f"::error file=tests/ci.toml::{e}")
            return 1
        except signing.Away as e:  # it waits with the run: the next one hands over its own
            print(f"::warning title=The app was not handed over::{e}")
    elif args.what == "version":
        try:
            version = signing.tag(os.environ["GITHUB_REPOSITORY"], args.commit, args.kind)
        except github.Error as e:
            print(f"::warning title=No version of the app::{e}")
            return 0
        print(f"{iphone.TAG}{version}" if version else "This commit has its version already.")
    elif args.what == "look":
        try:
            page = signing.there()
            why = signing.looks(page, bool(os.environ.get("APPLE_MEMBERSHIP"))) if page else ""
        except signing.Away as e:
            print(f"::warning title=The dashboard does not answer::{e}")
            why = ""
        print(f"To sign: {why}." if why else "Nothing is due.")
        with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a") as f:
            f.write(f"due={'true' if why else 'false'}\n")
    elif args.what == "sign":
        return signing.main()
    return 0


def cmd_iphone_open(root: Path, args) -> int:
    """The app of this checkout, open on a simulated iPhone: here on a Mac, on one of GitHub's anywhere else."""
    if not config.load(root).iphone:
        print("This repository has no iPhone app: `standards iphone new` makes one.", file=sys.stderr)
        return 2
    if args.picture and (Path(args.picture).is_absolute() or ".." in Path(args.picture).parts):
        print("--picture is a file in this repository, like .qa/pictures/home.png.", file=sys.stderr)
        return 2
    if args.on:
        return mymac.guarded(lambda: mymac.opens(root, args.step, args.still, args.picture))
    if sys.platform != "darwin":
        there = lambda **kw: hired.command(root, argparse.Namespace(mac=True, **kw))
        words = ["standards", "--root", ".", "iphone", "open", *([args.step] if args.step else []), *(["--still"] if args.still else []), *(["--picture", args.picture] if args.picture else [])]
        code = there(what="run", command=[shlex.join(words)], no_files=False)
        return code or (there(what="get", paths=[args.picture], to=str(root)) if args.picture else 0)
    with tempfile.TemporaryDirectory() as d:
        ctx = adapters.Context(root=root.resolve(), dir=root.resolve(), out=Path(d), suite=config.Suite(name="iphone-open", runner="iphone-look"), limit=1800)
        try:
            on = iphone_suites.opened(ctx, args.step, args.still, root.resolve() / args.picture if args.picture else None)
        except (iphone_suites.Theirs, providers.Failed) as e:
            print(e, file=sys.stderr)
            return 1
    print(f"{config.load(root).iphone.name} is open on {on}." + (f" Its picture: {args.picture}" if args.picture else ""))
    return 0


def cmd_hello(args) -> int:
    """For the start of an agent's session: what this repository tests, where the dashboard shows
    it, and how its branch stands. Says nothing outside a repository of the standard, and never fails a session."""
    try:
        root = root_of(args.root)
        stub = root / ".github/workflows/ci.yml"
        if not (root / "tests/ci.toml").is_file() and not (stub.is_file() and standard.CALLS.search(stub.read_text())):
            return 0
        print("This repository's tests and CI are standards': `standards check --cover` before a push, `standards review` for a fresh agent, `standards wait` after the push.")
        print("Suites: " + ", ".join(suites_of(root)) + ".")
        if pages := agents.links():
            print(pages)
        branch = changes.git(root, "branch", "--show-current").strip()
        if branch and branch not in ("main", "master"):
            github.TRIES = 1
            repo = github.here(root)
            pulls = github.get(f"repos/{repo}/pulls", head=f"{repo.split('/')[0]}:{branch}", state="open")
            for p in pulls[:1]:
                checks = github.get(f"repos/{repo}/commits/{p['head']['sha']}/check-runs", check_name="ci / required")["check_runs"]
                state = (checks[0]["conclusion"] or checks[0]["status"]) if checks else "not finished"
                more = "; `standards wait --now` lists the failures" if state == "failure" else ""
                print(f"Branch {branch}: pull request #{p['number']} \"{p['title']}\", CI: {state}{more}.")
    except Exception:  # noqa: BLE001 - a greeting that fails says nothing
        pass
    return 0


def cmd_tidy(args) -> int:
    done = tidy.tidy(Path(args.dir).resolve(), dry=args.dry_run)
    for path, why, n in done:
        print(f"{'would free' if args.dry_run else 'freed'} {tidy.human(n):>7}  {path} ({why})")
    if not done:
        print("Nothing to remove.")
    return 0


def cmd_agents(args) -> int:
    home = Path(args.home).expanduser() if args.home else Path.home()
    if args.what == "check":
        gaps = agents.missing(home)
        print("\n".join(gaps) if gaps else "The agents of this computer know how standards works.")
        return 1 if gaps else 0
    here = Path(args.dotfiles).expanduser() if args.dotfiles else next((d for d in (root_of(args.root),) if (d / "devbox.toml").is_file()), None)
    done = agents.dotfiles(here) if here else agents.setup(home)
    print("\n".join(f"+ {x}" for x in done) if done else "Already there: nothing changed.")
    if here and done:
        print("Commit it and open a pull request; every devbox that reads these dotfiles has it at its next sync.")
    return 0


# ---- CI -------------------------------------------------------------------------------------------


def _backends(path: str | None) -> dict | None:
    return _ci(path).get("backends")


def _brought(root: Path, at: str | None, mode: str, base: str | None, changed: list[str] | None) -> bool:
    """Whether a change is only what standards brings every repository (`[files]`), as this version has it. That was
    tried in all of them before the tag moved, with their own tests. On main also: the commit before must have
    passed there, since GitHub drops a run that waits for a newer one, and what it was to test would go untested."""
    if not at or mode not in ("pr", "main") or mode == "main" and os.environ.get("GITHUB_EVENT_NAME") != "push":
        return False  # (somebody who starts main by hand wants all of it)
    before = base if mode == "pr" else changes.git(root, "rev-parse", "HEAD^").strip()
    touched = changed if mode == "pr" else changes.git(root, "diff", "--name-only", "HEAD^", "HEAD").split() if before else []
    ours = {to: Path(at).parent / f for f, to in standard.read(Path(at)).get("files", {}).items()}
    try:
        if not before or not touched or not all(f in ours and (root / f).read_bytes() == ours[f].read_bytes() for f in touched):
            return False
        return mode == "pr" or any(r["conclusion"] == "success" and not machine.is_one(r) for r in github.get(
            f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/workflows/ci.yml/runs", head_sha=before, event="push", per_page=20)["workflow_runs"])
    except (OSError, KeyError, github.Error):
        return False


def _ci(path: str | None) -> dict:
    return standard.read(Path(path)).get("ci", {}) if path else {}


def cmd_release(args) -> int:
    """`standards release minor` asks CI for one. The other words are CI's own steps."""
    root, out = root_of(args.root) if args.what in release.KINDS else Path(args.root), Path(args.out)
    try:
        if args.what in release.KINDS:
            if not config.load(root).release:
                print("This repository releases nothing: tests/ci.toml has no [release].")
                return 2
            repo = github.here(root)
            # (over REST: `gh workflow run` wants GraphQL, which a session on claude.ai has not)
            github.call("POST", f"repos/{repo}/actions/workflows/ci.yml/dispatches", {"ref": github.get(f"repos/{repo}")["default_branch"], "inputs": {"mode": "release", "release": args.what}})
            print(f"The release run starts. `gh run watch -R {repo}` follows it, and nothing is published when a check fails.")
            return 0
        if args.what == "rehearse":
            release.rehearse(root_of(args.root), config.load(root_of(args.root)).release)
            return 0
        about = json.loads(args.about)
        cfg = config.load(root).release
        if args.what == "image":
            made = release.build_image(root, cfg, about, args.image, args.arch, out)
            print(f"{release.digest(made)[:12]}  {made.name}")
        elif args.what == "images":
            # The draft first: a release that is refused leaves no image behind.
            release.can_publish(root, cfg, about["version"])
            release.draft(root, cfg, args.repo, about, sorted(p for p in out.iterdir() if p.is_file()))
            pushed = release.push_images(root, cfg, about, args.repo.split("/")[0], Path(args.images))
            Path(args.sums).write_text("".join(f"{sha.removeprefix('sha256:')}  {image}\n" for image, sha in pushed.items()))
        elif args.what == "build":
            for p in release.build(root, cfg, about["version"], args.arch, out):
                print(f"{release.digest(p)[:12]}  {p.name}")
        elif args.what == "collect":
            print("\n".join(p.name for p in release.collect(root, cfg, about["tag"], out)))
        else:
            release.can_publish(root, cfg, about["version"])
            files = sorted(p for p in out.iterdir() if p.is_file())
            release.draft(root, cfg, args.repo, about, files)
            print(release.publish_crates(root, cfg, about["version"]))
            if release.publish(args.repo, about, files):
                release.latest_images(root, cfg, about, args.repo.split("/")[0])
            print(f"{about['tag']} is out: https://github.com/{args.repo}/releases/tag/{about['tag']}")
            github.upsert_issue(args.repo, report.ISSUE.format(mode="release"), report.TITLES["release"], None)
    except (release.Refused, subprocess.SubprocessError, github.Error, OSError) as e:
        print(f"::error title=The release stopped::{e}" if os.environ.get("GITHUB_ACTIONS") else f"The release stopped: {e}")
        if args.what in ("images", "publish"):
            mark = report.ISSUE.format(mode="release")
            url = f"https://github.com/{args.repo}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}"
            github.upsert_issue(args.repo, mark, report.TITLES["release"], f"{mark}\n**{json.loads(args.about)['tag']} stopped**: {e}\n\nRun its failed jobs again to go on where it stopped: [run]({url}).\n")
        return 1
    return 0


def _releasing(cfg: dict) -> list[str]:
    """The releases other runs are making now. Not known is none: a number that is taken stops the release later."""
    repo, me = os.environ.get("GITHUB_REPOSITORY"), int(os.environ.get("GITHUB_RUN_ID") or 0)
    if not cfg or not repo or not me:
        return []

    def planned(run: int) -> bool:
        jobs = github.every(f"repos/{repo}/actions/runs/{run}/jobs", "jobs")
        return any(j["name"].endswith("plan") and j["status"] == "completed" for j in jobs)
    try:
        runs = github.every(f"repos/{repo}/actions/workflows/ci.yml/runs", "workflow_runs", status="in_progress")
        return release.under_way(runs, me, cfg.get("when", "asked"), planned)
    except github.Error as e:
        print(f"What else is being released is not known: {e}")
        return []


def cmd_plan(args) -> int:
    root = Path(args.root)
    base = changes.base(root) if args.mode == "pr" else None
    changed = changes.files(root, base) if base else iphone.changed(root) if args.mode == "main" else None
    past = history.load(Path(args.history) if args.history else None)
    if args.night:  # (a suite the fix took away has nothing left to prove)
        have = night.exists(root)
        args.suite = ",".join(n for n in (x.strip() for x in args.suite.split(",")) if n in have) or "hygiene"
    brought = not args.suite and _brought(root, args.standard, args.mode, base, changed)

    def planned(nothing: bool) -> dict:
        return planner.plan(root, args.mode, history.tests(past), _backends(args.standard), not args.untrusted, changed, history.seconds(past),
                            one=args.suite or None, only=[t for t in (args.tests or "").splitlines() if t.strip()] or None,
                            before_merge=_ci(args.standard).get("before-merge") is True, works=history.works(past), nothing=nothing)
    p = planned(brought)
    if args.part:  # a new version that is tried: every suite, and of one in several parts this one
        p["jobs"] = [j for j in p["jobs"] if j["shard"][0] == int(args.part) % j["shard"][1] + 1]
    p["tree"] = merged.tree(root)
    if args.night:
        p["night"] = args.night
    if args.out and (args.night or args.mode in ("nightly", "release")) and any(j["runner"] == "bench" for j in p["jobs"]):
        p["since"] = night.last_green(os.environ.get("GITHUB_REPOSITORY", ""))
    if args.out:
        p["quarantined"] = sorted(history.quarantined(past, p["never_quarantine"], history.hold(os.environ.get("STANDARDS_QUARANTINE"))))
        if args.mode == "main" and os.environ.get("GITHUB_REPOSITORY"):
            p["merged"] = merged.ask(os.environ["GITHUB_REPOSITORY"], os.environ.get("GITHUB_SHA", ""), p["tree"])
    if base:  # the jobs have only the last commit: what the change added is worked out here
        p["changed_lines"] = {f: sorted(n) for f, n in changes.lines(root, base).items() if coverage.counts(f)}
        p["changed"] = changed
    cfg = config.load(root).release
    try:
        p["release"] = release.wanted(root, cfg, args.mode, args.release, args.ref, _releasing(cfg) if args.out and args.mode in ("main", "release") else [])
    except release.Refused as e:
        print(f"::error::{e}")
        return 1
    if brought and p["release"]:  # what is released was tested with everything, here or before
        p["jobs"], p["not_touched"], brought = (again := planned(False))["jobs"], again["not_touched"], False
    if brought and args.out:
        print("Only standards' own files changed, as every repository has them: they were tried here before the tag moved.")
    p["measured"] = sorted({j["suite"] for j in p["jobs"] if j["runner"] in job.MEASURED})
    before = None
    if p.get("merged"):
        before = {"run": p["merged"]["run"], "jobs": p["merged"].pop("jobs")}
    elif args.mode == "release" and args.out and os.environ.get("GITHUB_REPOSITORY"):
        before = merged.released(os.environ["GITHUB_REPOSITORY"], os.environ.get("GITHUB_SHA", ""), p["tree"])
    if before:
        p["jobs"], p["reused"] = merged.reuse(p["jobs"], before)
        if p["reused"]:
            print(f"Passed with this very content, in run {before['run']}, and not run again: " + ", ".join(r["id"] for r in p["reused"]))
    if p["release"]:
        print(f"Released when everything passes: {p['release']['tag']}, after {p['release']['last'] or 'nothing'}.")
    if args.out:
        matrix = runner.matrix(root, p["jobs"], history.seconds(past))
        p["uses"] = sorted(uses.so_far())
        Path(args.out).write_text(json.dumps(p))
        live.begin(Path(args.out).parent / "live.json")
        with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a") as f:
            f.write(f"jobs={json.dumps(matrix)}\n")
            f.write(f"release={json.dumps(p['release']) if p['release'] else ''}\n")
            f.write(f"release_tools={','.join(runner.PACKAGERS[k] for k in cfg.get('packages', []))}\n")
            f.write(f"release_crates={'crates-io' if cfg.get('crates') and not p['release'].get('pre') else ''}\n")
            f.write(f"release_images={json.dumps(release.image_jobs(cfg))}\n")
            f.write(f"release_archs={json.dumps([{'arch': a, 'runs_on': r} for a, r in release.RUNNERS.items() if cfg.get('binaries') or a == 'amd64'] if cfg.get('binaries') or cfg.get('run') else [])}\n")
        print(f"{len(p['jobs'])} jobs: " + ", ".join(j["id"] for j in p["jobs"]))
        if p["not_touched"]:
            print("Not affected by this change: " + ", ".join(p["not_touched"]))
    else:
        print(json.dumps(p, indent=2))
    return 0


def cmd_job(args) -> int:
    root, plan = Path(args.root), json.loads(Path(args.plan).read_text())
    known, records = suites_of(root), []
    lines = {f: set(n) for f, n in plan.get("changed_lines", {}).items()} or None
    past = history.tests(history.load(Path(args.history) if args.history else None))
    done = {r["id"]: r for r in report.gather(Path(args.out))}
    held = set(plan.get("quarantined", []))
    # On a second machine: which tests of a job were in doubt, and nothing where the job did not finish.
    second = json.loads(args.again) if args.again else None
    for id_ in args.ids:
        if id_ in done and job.state(done[id_], held) != "broken":  # this runner's try before this one had it
            records.append(done[id_])
            continue
        j = next(x for x in plan["jobs"] if x["id"] == id_)
        suite = known[j["suite"]]
        suite.whole_history = plan["mode"] in ("nightly", "release") or bool(plan.get("night"))
        own = {k.removeprefix(f"{suite.name}::"): v for k, v in past.items() if k.startswith(f"{suite.name}::")}
        if len(args.ids) > 1:
            print(f"::group::{id_}", flush=True)
        only = (second or {}).get(id_)
        with uses.Job() as used:
            r = job.run(root, j, suite, Path(args.out), only=only or j.get("only"), history=own, changed=lines, files=plan.get("changed"), plan_file=Path(args.plan), base=plan.get("since"))
        r["uses"], r["standards"] = sorted(used.names), uses.version()
        unsure = [] if second is not None else job.doubt(r, suite.runner or "", set((plan.get("merged") or {}).get("passed", [])))
        if only or unsure:
            r.update({"only": only} if only else {"doubt": unsure})
            (Path(args.out) / f"{job.slug(id_)}.json").write_text(json.dumps(r))
        if len(args.ids) > 1:
            print("::endgroup::", flush=True)
        for line in report.annotations([report.softened(r, held)]):
            print(line)
        _say(r, r["runner_seconds"])
        records.append(r)
    _finish(records)
    for r in records:  # what this program did beside its jobs is as much theirs
        r["uses"] = sorted({*r.get("uses", ()), *uses.so_far()})
        (Path(args.out) / f"{job.slug(r['id'])}.json").write_text(json.dumps(r))
    states = {job.state(r, held) for r in records}
    if "doubt" in states and "failed" not in states:
        print("What failed may be this machine's: it runs once more on a new one, which decides.")
    if states & {"broken", "doubt"}:
        with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a") as f:
            f.write("again=true\n")
    return 1 if "failed" in states else job.FRAMEWORK if "broken" in states else 0


def cmd_again(args) -> int:
    """The jobs that did not finish for standards' own reason, or never reported, and the tests whose failure
    may be the machine's: the matrix of the second round, each on a new runner."""
    root, plan = Path(args.root), json.loads(Path(args.plan).read_text())
    held, records = set(plan.get("quarantined", [])), {r["id"]: r for r in report.gather(Path(args.results))}
    states = {k: job.state(r, held) for k, r in records.items()}
    again = [j for j in plan["jobs"] if states.get(j["id"], "broken") == "broken"]
    # Where something failed for sure the run is red whatever a second machine says.
    unsure = [j for j in plan["jobs"] if states.get(j["id"]) == "doubt"] if "failed" not in states.values() else []
    jobs = runner.matrix(root, again, second=True) + runner.doubtful(root, unsure, {j["id"]: records[j["id"]]["doubt"] for j in unsure})
    with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a") as f:
        f.write(f"jobs={json.dumps(jobs)}\nany={'true' if jobs else 'false'}\n")
    print("Tried again on a new runner: " + ", ".join(j["id"] for j in again + unsure) if jobs else "Every job finished.")
    return 0


def cmd_machine(args) -> int:
    return hired.command(Path(args.root), args)


def cmd_on_machine(args) -> int:
    """A machine's own side (docs/machines.md). It is no check: a machine that cannot be had is said to the
    host and in a warning, and the run is not red for it."""
    root = Path(args.root)
    if args.what == "work":
        return worker.main()
    if args.what == "up":
        return machine.up(root_of(args.root), args.suite, args.system)
    try:
        if args.what == "hello":
            args.system = args.system or "linux"
            machine.hello(root, args.system, args.address, args.session)
            with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a") as f:
                f.write(f"job={json.dumps(machine.needs(root, args.system))}\n")
            print("The host let this machine in.")
        elif args.what == "run":
            machine.run(root)
        elif args.what == "away":
            machine.away(root)
        else:
            return machine.close(root)
    except machine.Over:
        print("The host does not want this machine any more.")
    except machine.Refused as e:
        print(f"::warning title=No machine::{e}")
        return 1 if args.what == "away" or machine.tried(args.address) else 0
    return 0


def cmd_remove(args) -> int:
    def work() -> int:
        if args.what == "agents":
            print("\n".join(f"✓ {line}" for line in agents.remove(Path.home())) or "They were told nothing.")
            return 0
        return setup.take_out(args.what) if args.what else setup.remove()
    return setup.guarded(work, f"standards remove{f' {args.what}' if args.what else ''}")


def cmd_night(args) -> int:
    """As a run of the default branch or a check of a night ends: what that night's issue says is brought up to date,
    and what is to be checked now is said. Nothing in it can turn a run red."""
    env, at = os.environ, Path(args.record)
    repo = env.get("GITHUB_REPOSITORY", "")
    try:
        run, of = json.loads(at.read_text()), args.of or ""
        url = f"{github.WEB}/{repo}/actions/runs/{run['run_id']}"
        detail = report.comment(run, url).removeprefix(report.MARK).strip() if of and run["outcome"] == "failed" else ""
        got = night.settle(repo, run, env.get("STANDARDS_SHA", ""), Path(args.root), env.get("DEFAULT_BRANCH", "main"), of, detail)
    except (github.Error, config.ConfigError, OSError, KeyError, ValueError, TypeError) as e:
        print(f"::warning title=A failed night::What is left of it is not known: {type(e).__name__}: {e}")
        return 0
    if not got:
        print("No night to settle.")
        return 0
    run["night"] = got
    run = uses.unfold(run)
    at.write_text(json.dumps(uses.fold({**run, "uses": sorted({*run.get("uses", ()), *uses.so_far()})})))
    print(f"Of the night {got['of']}: left {', '.join(got['left']) or 'nothing'}; checked next: {', '.join(got['next']) or 'nothing'}")
    if got["next"]:
        with open(env.get("GITHUB_OUTPUT", os.devnull), "a") as f:
            f.write(f"check={', '.join(got['next'])}\nof={got['of']}\n")
    return 0


def cmd_report(args) -> int:
    plan = json.loads(Path(args.plan).read_text())
    past = history.load(Path(args.history) if args.history else None)
    env = os.environ
    about = {"repository": env.get("GITHUB_REPOSITORY", ""), "run_id": env.get("GITHUB_RUN_ID", ""), "commit": args.commit or env.get("GITHUB_SHA", ""),
             "ref": env.get("GITHUB_REF", ""), "started": args.started or history.now(), "ended": history.now(), "tree": plan.get("tree", "")}
    said = history.hold(env.get("STANDARDS_QUARANTINE"))
    apart = history.quarantined(past, plan.get("never_quarantine", []), said)
    jobs = report.gather(Path(args.results))
    try:
        report.times(jobs, github.every(f"repos/{about['repository']}/actions/runs/{about['run_id']}/jobs", "jobs"), about["started"])
    except (github.Error, KeyError, ValueError) as e:  # numbers for the dashboard: a report is whole without them
        print(f"How long jobs waited is not known: {e}")
    run = report.assemble(plan, jobs + plan.get("reused", []), about, apart)
    run["quarantine"] = history.held(past, apart)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "record.json").write_text(json.dumps(run))
    (out / "failures.json").write_text(json.dumps(report.failures(run), indent=2))
    if args.new_history:
        Path(args.new_history).write_text(json.dumps(history.update(past, run, said, plan.get("merged"),
                                                                   set(plan["measured"]) if "measured" in plan else {j["suite"] for j in plan["jobs"] if j["runner"] in job.MEASURED})))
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
    said = report.issue(run, url) if args.issues else None
    if said and run["mode"] == "nightly" and said[2]:
        said = (*said[:2], said[2] + night.note(night.begin(run, env.get("STANDARDS_SHA", ""))))
    if said:
        try:
            github.upsert_issue(about["repository"], *said)
        except github.Error as e:
            print(f"The issue was not written: {e}")
    if args.issues and env.get("DEFAULT_BRANCH") and about["ref"] == f"refs/heads/{env['DEFAULT_BRANCH']}" and (run["mode"] in ("main", "nightly") or plan.get("night")):
        try:  # a failed night whose list this run can shorten: `night` does, with the default branch's files at hand
            if run["mode"] == "nightly" and run["outcome"] == "failed" or run["mode"] != "nightly" and night.find(about["repository"])[0]:
                with open(env.get("GITHUB_OUTPUT", os.devnull), "a") as f:
                    f.write("night=true\n")
        except github.Error as e:
            print(f"Whether a night has failed is not known: {e}")
    for line in report.annotations(run["jobs"])[:10]:
        print(line)
    print(text if not args.pull else f"{run['outcome']}: {len(report.failures(run))} failed")
    (out / "record.json").write_text(json.dumps(uses.fold({**run, "uses": sorted({*plan.get("uses", ()), *uses.so_far()}), "standards": uses.version()})))
    return {"passed": 0, "failed": 1, "pending": job.FRAMEWORK}[run["outcome"]]


def _options_check(c) -> None:
    c.add_argument("--all", action="store_true", help="everything of the first tier, not only what the change affects")
    c.add_argument("--cover", action="store_true", help="also say which lines of the change no test runs")
    c.add_argument("--limit", type=int, default=CHECK_LIMIT, help="seconds a suite may take")


def _options_wait(w) -> None:
    w.add_argument("sha", nargs="?")
    w.add_argument("--now", action="store_true", help="say what is known now and end")


def _options_why(y) -> None:
    y.add_argument("run")


def _options_run(r) -> None:
    r.add_argument("suite")
    r.add_argument("tests", nargs="*")
    r.add_argument("--install", action="store_true", help="install what it needs, as CI does")
    r.add_argument("--limit", type=int)
    r.add_argument("--on", choices=("ci",), help="on GitHub's machines, from what is in the checkout now")
    r.add_argument("--system", help="with --on ci: which of the suite's systems")


def _long(text: str) -> int:
    """30m, 1h, 90s -> seconds"""
    m = re.fullmatch(r"(\d+)([smh])", text)
    if not m or (n := int(m[1]) * {"s": 1, "m": 60, "h": 3600}[m[2]]) > 3600:
        raise argparse.ArgumentTypeError(f"{text!r} is no time of at most an hour, such as 30m")
    return n


def _options_machine(z) -> None:
    kind = z.add_subparsers(dest="what", required=True, metavar="WHAT")

    def one(name, help_):
        q = kind.add_parser(name, help=help_, description=help_[0].upper() + help_[1:] + ".")
        q.add_argument("--mac", action="store_true", help="a Mac, with Xcode and an iPhone (else Linux, with Docker and KVM)")
        return q

    def where(q):
        q.add_argument("--long", action="store_true", help="it may take longer than the 5 hours 50 a machine of GitHub's stays: one of another service, where the owner connected any")
        q.add_argument("--wait", type=_long, metavar="TIME", help="how long to wait for it: 10m, at most 1h; 0m for as long as it takes. A Mac is waited for 3 minutes unless you say; it stays asked for, and the same command later goes on with it")
        q.add_argument("--no-wait", action="store_true", help="where none is free, end with 3 at once and do not wait in line")
        q.add_argument("--on", default="", metavar="SERVICE", help="where a new one comes from: github, freestyle or instabox (GitHub, else what has room)")
    x = one("run", "runs a command there as if it ran here: starts the machine if there is none, sends the checkout as it is, gives back output and exit code")
    x.add_argument("--no-files", action="store_true", help="leave the files there as they are")
    x.add_argument("--in", dest="within", default="", metavar="NAME", help="as root in a virtual machine that `up` left")
    x.add_argument("--serve", type=int, default=0, metavar="PORT", help="it is a server at this port: opens it here once it answers, until this is stopped")
    x.add_argument("--detach", action="store_true", help="do not wait for its end: `follow` does, also from another shell")
    x.add_argument("--hold", type=_long, metavar="TIME", help="keep the machine this long after each command, also when CI waits for a runner: 30m, at most 1h; 0m lets it go")
    x.add_argument("--keep", action="append", metavar="PATH", help="a file or folder that stays on the dashboard for a week once the command has ended")
    where(x)
    x.add_argument("command", nargs=argparse.REMAINDER, metavar="COMMAND")
    x = one("follow", "shows what a command that was detached prints, and gives back its exit code")
    x.add_argument("number", nargs="?", type=int, default=0, metavar="NUMBER", help="which (the last one that runs)")
    x = one("start", "starts it and waits until it is ready, to have it later without a wait")
    x.add_argument("--hold", type=_long, metavar="TIME", help="as with `run`")
    where(x)
    x = kind.add_parser("up", help="makes the virtual machines of a suite there and leaves them up, for whoever wants to use what the suite tests")
    x.add_argument("suite")
    x.add_argument("--system", default="", help="one of the suite's systems (its first)")
    x = one("open", "a port of it at an address here, until this is stopped: a page, an API")
    x.add_argument("port", type=int)
    x.add_argument("--in", dest="within", default="", metavar="NAME", help="a virtual machine's that `up` left")
    x.add_argument("--host", default="", help="the name it is asked by (the Host header), where it answers to its own alone")
    x.add_argument("--at", type=int, default=0, metavar="PORT", help="another port here")
    x = one("get", "fetches files and folders from it")
    x.add_argument("paths", nargs="+", metavar="PATH")
    x.add_argument("--to", default=".", help="a folder here (this one)")
    kind.add_parser("list", help="this checkout's machines")
    kind.add_parser("stop", help="ends them; without it one ends after ten minutes without work")


def _options_review(v) -> None:
    v.add_argument("part", nargs="?", choices=review.PARTS, help="what to give the agent that looks at this part")
    v.add_argument("--check", action="store_true", help="only say what is still due: the review, the pictures")


def _options_iphone(o) -> None:
    phone = o.add_subparsers(dest="what", required=True, metavar="WHAT")  # (one without a help is CI's own, and not listed)
    n = phone.add_parser("new", help="a small app that already works, in ios/, and [iphone] in tests/ci.toml", description="A small app that already works, in ios/, and [iphone] in tests/ci.toml. Asks what it is not told.")
    n.add_argument("--name", default="", help="what stands under its icon")
    n.add_argument("--id", default="", help="the end of its name at Apple and of its page, which can never change (the repository's name)")
    n.add_argument("--colour", default="", help="its icon's, like #2663eb")
    n.add_argument("--with", dest="with_", default="", metavar="PARTS", help="also widgets, share, notifications")
    op = phone.add_parser("open", help="build this checkout's app and open it on a simulated iPhone, here or on a Mac of GitHub's")
    op.add_argument("step", nargs="?", default="", help="a step of its demo; without one, the app itself")
    op.add_argument("--still", action="store_true", help="nothing in it moves, as for CI's pictures")
    op.add_argument("--on", default="", choices=[mymac.WORD], help="on the owner's own Mac")
    op.add_argument("--picture", default="", metavar="FILE", help="also photograph it, into this file of the repository")
    phone.add_parser("setup", help="once for all apps: Apple's key, with which they are signed for your iPhones").add_argument("--again", action="store_true", help="ask for everything anew")
    phone.add_parser("apps", help="this repository's app: its versions, what is being signed, which iPhones have it")
    x = phone.add_parser("try", help="sign what a pull request makes of the app, to install it beside the real one")
    x.add_argument("pull", metavar="PULL")
    x = phone.add_parser("send", help="ring the owner's iPhones: a press there installs the app, or what a pull request makes of it")
    x.add_argument("pull", nargs="?", default="", metavar="PULL")
    x = phone.add_parser("back", help="an earlier version comes out again, as the next one")
    x.add_argument("version", metavar="VERSION")
    phone.add_parser("people", help="whom apps are shared with, and what they have of them")
    x = phone.add_parser("share", help="share apps with somebody, and print the link to give to them; a name that is there gets more apps")
    x.add_argument("person", metavar="NAME")
    x.add_argument("--apps", required=True, metavar="A,B")
    x.add_argument("--note", default="", metavar="TEXT", help="a line of yours that stands on their page")
    phone.add_parser("link", help="print somebody's link again").add_argument("person", metavar="NAME")
    x = phone.add_parser("unshare", help="stop sharing: their apps close when they are next opened online")
    x.add_argument("person", metavar="NAME")
    x.add_argument("--apps", default="", metavar="A,B", help="only these")
    b = phone.add_parser("before")
    b.add_argument("--to", required=True)
    k = phone.add_parser("pictures")
    k.add_argument("--results", required=True)
    k.add_argument("--pull", type=int)
    k.add_argument("--commit", default="")
    g = phone.add_parser("give")
    g.add_argument("--results", required=True)
    g.add_argument("--pull", type=int)
    g.add_argument("--commit", required=True)
    version = phone.add_parser("version")
    version.add_argument("--commit", required=True)
    version.add_argument("--kind", choices=["minor", "patch"], default="minor")
    phone.add_parser("look")
    phone.add_parser("sign")


def _options_tidy(t) -> None:
    t.add_argument("dir", nargs="?", default=".")
    t.add_argument("--dry-run", action="store_true")


def _options_setup(u) -> None:
    u.add_argument("what", nargs="?", default="", metavar="WHAT", help="dashboard, iphone, agents, or the name of a repository; without one, standards itself")
    u.add_argument("--again", action="store_true", help="with iphone: ask for everything anew")


def _options_agents(a) -> None:
    a.add_argument("what", choices=("setup", "check"), help="put it there, or say what is missing")
    a.add_argument("--dotfiles", metavar="DIR", help="a devbox dotfiles repository to add it to instead")
    a.add_argument("--home", help=argparse.SUPPRESS)


def _options_release(e) -> None:
    e.add_argument("what", choices=(*release.KINDS, "rehearse", "build", "image", "collect", "images", "publish"), metavar="{patch,minor,major,pre}")
    e.add_argument("--about", default="{}", help=argparse.SUPPRESS)
    e.add_argument("--arch", default=release.host_arch(), help=argparse.SUPPRESS)
    e.add_argument("--out", default="dist", help=argparse.SUPPRESS)
    for hidden in ("--repo", "--image", "--images", "--sums"):
        e.add_argument(hidden, default="", help=argparse.SUPPRESS)


def _options_plan(p) -> None:
    p.add_argument("--mode", required=True, choices=planner.MODES)
    for flag in ("--history", "--standard", "--out", "--release"):
        p.add_argument(flag)
    p.add_argument("--ref", default="")
    p.add_argument("--suite", default="")
    p.add_argument("--tests", default="")
    p.add_argument("--night", default="", help="the failed nightly run these suites are of")
    p.add_argument("--part", default="", help="a number: of a suite in several parts only one, chosen by it")
    p.add_argument("--untrusted", action="store_true")


def _options_job(j) -> None:
    j.add_argument("ids", nargs="+")
    j.add_argument("--plan", required=True)
    j.add_argument("--out", required=True)
    j.add_argument("--history")
    j.add_argument("--again", help="on a second machine: the tests to run of each job, as JSON; of a job that is not in it, all")


def _options_on_machine(m) -> None:
    m.add_argument("what", choices=("hello", "run", "work", "close", "up", "away"))
    m.add_argument("suite", nargs="?", default="")
    m.add_argument("--system", default="")
    m.add_argument("--address", default="")
    m.add_argument("--session", default="")


def _options_again(g) -> None:
    g.add_argument("--plan", required=True)
    g.add_argument("--results", required=True)


def _options_night(n) -> None:
    n.add_argument("--record", required=True)
    n.add_argument("--of", default="")


def _options_report(q) -> None:
    for flag in ("--plan", "--results", "--out"):
        q.add_argument(flag, required=True)
    for flag in ("--history", "--new-history", "--commit", "--started"):
        q.add_argument(flag)
    q.add_argument("--pull", type=int)
    q.add_argument("--issues", action="store_true", help="open, change or close the issue of a run no pull request shows")


# What the workflow asks for, and what people do. They are apart, and only the options of the one that was asked for are
# read: a new command for people is then no change of what every job runs (affects.py).
STAGES = [
    ("plan", cmd_plan, _options_plan, ""),
    ("job", cmd_job, _options_job, ""),
    ("again", cmd_again, _options_again, ""),
    ("night", cmd_night, _options_night, ""),
    ("report", cmd_report, _options_report, ""),
]
COMMANDS = [
    ("check", cmd_check, _options_check, "before a push: format, lint and the affected tests"),
    ("wait", cmd_wait, _options_wait, "after a push: every failure of its CI run, as each job ends"),
    ("why", cmd_why, _options_why, "the failures of any run"),
    ("run", cmd_run, _options_run, "one suite as CI runs it"),
    ("machine", cmd_machine, _options_machine, "a machine of GitHub's that stays and runs what you tell it, with this checkout"),
    ("review", cmd_review, _options_review, "how many fresh agents review the change, and what to give each"),
    ("suites", cmd_suites, None, "the repository's suites"),
    ("hello", cmd_hello, None, ""),
    ("join", lambda args: desk.join(root_of(args.root), args.name), lambda j: j.add_argument("name", nargs="?", default="", metavar="REPOSITORY", help="only to be sure which one is meant"), "hold this repository to the standard: its settings, its CI"),
    ("iphone", cmd_iphone, _options_iphone, "an iPhone app of this repository, installed without the App Store"),
    ("tidy", cmd_tidy, _options_tidy, "remove build output nobody uses, below a folder"),
    ("agents", cmd_agents, _options_agents, "tell the agents of this computer how standards works"),
    ("release", cmd_release, _options_release, "release what is on the default branch, once every check passes"),
    ("setup", lambda args: setup.main(args.what, args.again), _options_setup, "CI for all your repositories, in your GitHub account: asks, and does the rest"),
    ("settings", lambda args: setup.guarded(setup.choices, "standards settings"), None, "what your repositories are held to, with questions"),
    ("undo", lambda args: setup.guarded(lambda: setup.undo(args.number), f"standards undo {args.number}"), lambda u: u.add_argument("number", type=int), "take a change back that `setup` or `settings` made, by its number"),
    ("update", lambda args: setup.guarded(lambda: setup.update(args.version), "standards update"), lambda u: u.add_argument("version", nargs="?", default="", metavar="VERSION", help="this one and not the newest, such as 2.1.0"), "the newest version, here and in your repositories"),
    ("remove", cmd_remove, lambda r: r.add_argument("what", nargs="?", default="", metavar="REPOSITORY", help="only this one; or `agents`; without one, all of standards"), "take a repository out, or all of standards"),
    ("on-machine", cmd_on_machine, _options_on_machine, ""),
]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        return setup.guarded(setup.overview, "standards")
    if argv[0] == "--version":
        print(setup.says_version())
        return 0
    ap = argparse.ArgumentParser(prog="standards", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=".", help=argparse.SUPPRESS)
    ap.add_argument("--version", action="version", help="which version this is", version="")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="COMMAND")
    asked = next((a for a in argv if not a.startswith("-")), "") if argv[:1] != ["--root"] else (argv[2:3] or [""])[0]
    for name, work, options, help_ in STAGES if any(asked == s[0] for s in STAGES) else COMMANDS:
        p = sub.add_parser(name, **({"help": help_} if help_ else {}))  # (one without is not listed)
        p.set_defaults(work=work)
        if options and (asked == name or asked not in {c[0] for c in COMMANDS}):
            options(p)
    if mymac.asked(argv[2:] if argv[:1] == ["--root"] else argv):
        return mymac.command(Path(argv[1] if argv[:1] == ["--root"] else "."), argv[3:] if argv[:1] == ["--root"] else argv[1:])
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
    if os.environ.get("GITHUB_ACTIONS") or os.environ.get(uses.FOLDER):
        uses.watch()
    code = main()
    setup.hint()
    sys.exit(code)
