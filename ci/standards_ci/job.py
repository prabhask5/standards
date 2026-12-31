"""One job of a plan, start to end (ARCHITECTURE.md § Whose failure it is): what it needs is provided, its tests run
through their adapter, each failed test runs once more by itself, and what became of everything is
one JSON file. Who owns a failure follows from where it happened, never from a log."""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
import traceback
from dataclasses import asdict, replace
from pathlib import Path

from . import adapters, live, optimize, plan, providers, shell
from .config import Suite

AGAIN = 10     # more failed tests than this is broken code, not chance: none is run again
FRAMEWORK = 3  # the exit code of a job that failed for standards' own reason
MEASURED = ("bench", "iphone-budgets")  # their numbers say as much about the machine as about the program


def slug(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9.-]+", "-", text).strip("-")


def run(root: Path, job: dict, suite: Suite, out: Path, install: bool = True, history: dict | None = None,
        only: list[str] | None = None, limit: float | None = None, related: list[str] | None = None,
        changed: dict[str, set[int]] | None = None, files: list[str] | None = None, plan_file: Path | None = None, base: str | None = None) -> dict:
    """Run the job and return its record (record.JOB), also written to out/<id>.json."""
    out = out.resolve() / slug(job["id"])
    out.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    if job.get("system") and suite.run:
        suite = replace(suite, run=suite.run.replace("{system}", job["system"]))
    ctx = adapters.Context(root=root.resolve(), dir=(root / suite.dir).resolve(), out=out, suite=suite,
                           limit=limit or job.get("limit_s"), shard=tuple(job.get("shard") or (1, 1)), related=related, changed=changed, files=files, base=os.environ.get("STANDARDS_BASE") or base, container=suite.container or None, whole=suite.whole_history, system=job.get("system"))
    if ctx.shard[1] > 1:
        ctx.pick = lambda ids, tests=None: optimize.into(ids, history or {}, ctx.shard[1], tests)[ctx.shard[0] - 1]
    ctx.env.update({"CI": "true", "STANDARDS": "2"} if install else {"STANDARDS": "2"})
    ctx.env["STANDARDS_KEEP"] = str(out / "traces")  # what a suite leaves here is kept with the run
    if suite.runner not in plan.QUICK:
        ctx.env["STANDARDS_BASE"] = ""  # standards' own; a repository's tests run as if it were not there
    if install and suite.runner in providers.RUST:
        # No debug information and nothing incremental: a test build of a third of the size, and a
        # cache that fits. A panic still names its line.
        ctx.env.update({"CARGO_INCREMENTAL": "0", "CARGO_PROFILE_DEV_DEBUG": "line-tables-only", "CARGO_PROFILE_TEST_DEBUG": "line-tables-only", "CARGO_TERM_COLOR": "never"})
    ctx.live = live.follow(plan_file, job, suite.runner or "")
    bench = ctx.bench = providers.Bench(live=ctx.live)
    ctx.env[live.ADDRESS] = ""  # not for the tests
    tests: list[dict] = []
    adapter = adapters.get(suite.runner or "")
    try:
        if adapter is None:
            raise providers.Failed(f"standards has no adapter for {suite.runner!r} yet")
        providers.provide(ctx, bench, install)
        first = adapter(ctx, only)
        tests = _verdicts(ctx, adapter, first, only)
        if any(t["verdict"] in ("failed", "timed-out", "flaky") for t in tests):
            logs = providers.service_logs(ctx)
            if logs:
                (out / "services.log").write_text(logs)
    except providers.Theirs as e:
        tests = [_broken(e.message, e.output, e.command)]
    except adapters.Outside as e:
        bench.note(providers.Step(e.args[0], 0, False, error=shell.tail(e.args[1], 20, 3000)))
    except providers.Failed as e:
        if adapter and all(s.ok for s in bench.steps):  # it could not run its tests: nothing passed
            bench.note(providers.Step(f"{suite.name} runs", 0, False, error=shell.tail(str(e), 40, 4000)))
    except Exception:  # an adapter that broke is standards' bug, whatever the repository did
        bench.note(providers.Step(f"the {suite.runner} adapter", 0, False, error=shell.tail(traceback.format_exc(), 20, 3000)))
    finally:
        bench.close()
        if ctx.live:
            ctx.live.close()
    if adapter is None:
        bench.steps.append(providers.Step("adapter", 0, False, error=f"no adapter for {suite.runner!r}"))
    record = {"id": job["id"], "suite": suite.name, "tier": job.get("tier", 1), "runner_seconds": round(time.monotonic() - started, 1),
              "queue_seconds": 0, "tests": tests, "steps": [s.record() for s in bench.steps]}
    record.update(_supplied())
    ran = ctx.lines.of(changed) if changed else {}
    if ran:
        record["changed_lines"] = ran
    (out.parent / f"{slug(job['id'])}.json").write_text(json.dumps(record))
    return record


def _supplied() -> dict:
    """What this runner was given and by whom, for the numbers and for the supply (ARCHITECTURE.md § The supply):
    its name, whether its packages were in the cache, and the images of Docker Hub's its tests asked for."""
    out: dict = {k: v for k, v in (("runner", os.environ.get("STANDARDS_RUNNER")),) if v}
    cache = os.environ.get("STANDARDS_CACHE", "")
    if cache:
        out.update(cache_hits=int(cache == "hit"), cache_misses=int(cache != "hit"))
    images: dict[str, str] = {}
    for file in ("docker.json", "machines.json"):
        try:
            images.update(json.loads((Path(os.environ["STANDARDS_GATEWAY"]) / file).read_text()).get("images", {}))
        except (KeyError, OSError, ValueError, AttributeError):
            continue
    if images:
        out["images"] = sorted(k for k, v in images.items() if v != "nobody")
        misses = sorted(k for k, v in images.items() if v != "hub")
        if misses:
            out["gateway_misses"] = misses
    return out


def _broken(message: str, output: str, command: str | None) -> dict:
    file, line, said = first_error(output)
    return {"name": message, "seconds": 0, "verdict": "failed", "attempts": 1, "message": said or message, "output": output, **({"file": file, "line": line} if file else {}), **({"command": command} if command else {})}


FIRST = [
    # rustc: the error, and where it is on the next line
    re.compile(r"^error(?:\[E\d+\])?: (?P<said>(?!could not compile|aborting).+)\n(?:\s+--> (?P<file>[^\s:]+):(?P<line>\d+))?", re.M),
    # gcc, clang, tsc, go: file:line:column: words
    re.compile(r"^(?P<file>[\w@./+-]+\.\w+)[:(](?P<line>\d+)(?:[:,]\d+)?\)?: (?P<said>(?:fatal )?error:? .+|error TS\d+: .+)$", re.M),
    re.compile(r"^(?P<file>[\w@./+-]+\.go):(?P<line>\d+)(?::\d+)?: (?P<said>.+)$", re.M),
    # docker build: what the step that failed said, else which it was
    re.compile(r"^#\d+ [\d.]+ (?P<said>.*(?:\b[Ee]rror\b|ERR!|\bERROR\b).+)(?P<file>(?!))?(?P<line>(?!))?$", re.M),
    re.compile(r"^ERROR: (?P<said>failed to .+)(?P<file>(?!))?(?P<line>(?!))?$", re.M),
    # playwright: the last words of a server that did not start (npm and go add how it ended)
    re.compile(r"^\[WebServer\] (?P<said>(?!exit status).+)(?P<file>(?!))?(?P<line>(?!))?(?=(?:\n\[WebServer\] (?:exit status \d+)?)*\s*\Z)", re.M),
]
STARTED = ("vitest", "jest", "playwright")  # what begins to run without a build: it did not start, or its code is wrong


def first_error(output: str) -> tuple[str | None, int | None, str | None]:
    """Where a build stopped first and why: what is said of code that does not build."""
    text = shell.clean(output)
    for pattern in FIRST:
        m = pattern.search(text)
        if m:
            file = m["file"] if m["file"] and not m["file"].startswith("/") else None
            return file, int(m["line"]) if file and m["line"] else None, m["said"].strip()[:300]
    return None, None, None


def _verdicts(ctx: adapters.Context, adapter, first: adapters.Outcome, only: list[str] | None = None) -> list[dict]:
    """The tests' records, each failed one run once more by itself: one that passes then is flaky. Tests that
    did not start are started once more: a server of theirs may have found its port taken."""
    if first.broken and ctx.late:  # its time was over before a report was written: that says nothing of the code
        first = adapters.Outcome([*first.tests, adapters.Test("", "the suite", verdict="timed-out", message="ran out of time", output=first.broken, command=first.broken_command)])
    if first.broken and not first.tests and ctx.suite.runner in STARTED:
        print("standards: the tests did not start; they are started once more", flush=True)
        second = adapter(ctx, only)
        if not second.broken:
            late = {**_broken("the tests did not start", first.broken, first.broken_command), "verdict": "flaky", "attempts": 2}
            return [late, *_verdicts(ctx, adapter, second)]
    tests = {i: _record(t) for i, t in enumerate(first.tests)}
    failed = [(i, t) for i, t in enumerate(first.tests) if t.verdict in ("failed", "timed-out")]
    checks = ctx.suite.runner in plan.QUICK or ctx.suite.runner in ("command", "bench")  # the same input gives the same answer
    if failed and len(failed) <= AGAIN and not checks and all(t.id for _, t in failed):
        print(f"standards: {len(failed)} failed; each runs once more by itself", flush=True)
        try:
            second = adapter(ctx, [t.id for _, t in failed])
        except providers.Failed:
            second = adapters.Outcome()  # what the first run said stands
        passed = {t.id for t in second.tests if t.verdict == "passed"} - {t.id for t in second.tests if t.verdict in ("failed", "timed-out")}
        for i, t in failed:
            tests[i]["attempts"] = 2
            if t.id in passed:
                tests[i]["verdict"] = "flaky"
    out = list(tests.values())
    if first.broken:
        out.insert(0, _broken("the code does not build" if ctx.suite.runner not in STARTED else "the tests did not start",
                              first.broken, first.broken_command))
    return out


def _record(t: adapters.Test) -> dict:
    d = {k: v for k, v in asdict(t).items() if v is not None}
    d["seconds"] = round(d["seconds"], 3)
    return {**d, "attempts": 1}


def state(record: dict, held: set[str] = frozenset()) -> str:
    """failed (the repository's), broken (standards'), or passed. `held` is the quarantined tests, which decide
    nothing. A record whose failures are all in `doubt` is what a new machine has to say first."""
    failed = [t for t in record["tests"] if t["verdict"] in ("failed", "timed-out") and f"{record['suite']}::{t.get('id')}" not in held]
    if failed:
        return "doubt" if all(t.get("id") in record.get("doubt", []) for t in failed) else "failed"
    return "broken" if any(not s["ok"] for s in record["steps"]) else "passed"


def doubt(record: dict, runner: str, passed: set[str]) -> list[str]:
    """The failures that may be the machine's (ARCHITECTURE.md § Whose failure it is): of a test that passed on
    the pull request with this very code, and of a time or size measured on a machine that others share."""
    return [t["id"] for t in record["tests"] if t["verdict"] in ("failed", "timed-out") and t.get("id")
            and (runner == "bench" or f"{record['suite']}::{t['id']}" in passed)]


def settle(first: dict, second: dict) -> dict:
    """The record of a job whose doubtful failures ran again on a new machine: what passed there is flaky, and
    what that machine could not say stays as it was."""
    by: dict[str, list[dict]] = {}
    for t in second["tests"]:
        by.setdefault(t.get("id") or "", []).append(t)
    tests = []
    for t in first["tests"]:
        new = by.get(t["id"], []) if t["verdict"] in ("failed", "timed-out") and t.get("id") in second["only"] else []
        bad = next((n for n in new if n["verdict"] in ("failed", "timed-out")), None)
        if bad:
            t = {**bad, "attempts": t["attempts"] + bad["attempts"]}
        elif any(n["verdict"] in ("passed", "flaky") for n in new):
            t = {**t, "verdict": "flaky", "attempts": t["attempts"] + new[0]["attempts"]}
        tests.append(t)
    both = {"uses": sorted({*first.get("uses", ()), *second["uses"]})} if second.get("uses") else {}
    return {**{k: v for k, v in first.items() if k != "doubt"}, "tests": tests, **both}


def scratch() -> Path:
    """Where a run's files go: outside the checkout, so no formatter or hygiene check sees them."""
    base = os.environ.get("RUNNER_TEMP") or os.environ.get("DEVBOX_SESSION_DIR") or tempfile.gettempdir()
    return Path(tempfile.mkdtemp(prefix="standards-", dir=base))
