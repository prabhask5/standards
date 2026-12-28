"""Go: `go test -json`, one event for each thing that happens."""

from __future__ import annotations

import json
import os
import re
import shutil

from .. import coverage, shell
from . import Context, Outcome, Test

AT = re.compile(r"^\s*([\w./-]+_test\.go):(\d+): (.*)$", re.M)
# Where no line of a test says it: Go itself ("race detected during execution of test"), or a panic.
GO = re.compile(r"^(?:\s*testing\.go:\d+: |(?=panic: ))(.*?)(?: \[recovered.*)?$", re.M)


def run(ctx: Context, only: list[str] | None = None) -> Outcome:
    """`only` holds `package::TestName` ids. A subtest is rerun by its parent, which sets it up."""
    if only is None:
        # `tests` of a suite: the packages it has, with a build tag in front when they have one
        # ("-tags=container", "./tests/container").
        words = [x for x in ctx.suite.tests if x.startswith("-")]
        some = " ".join([*words, *([x for x in ctx.suite.tests if x not in words] or ["./..."])])
        packages = ctx.shell(f"go list {some}", limit=300)
        if not packages.ok:
            return Outcome(broken=shell.tail(packages.output, 80, 8000), broken_command=f"{ctx.where()}go list {some}")
        found = [p for p in packages.output.split() if "/" in p or "." in p or p.isidentifier()]
        if ctx.related is not None:
            found = affected(ctx, found)
        if ctx.pick:
            found = ctx.pick(found)
        if not found:
            return Outcome()
        profile = ctx.out / "cover.out"
        measure = f"-coverpkg=./... -coverprofile={profile} " if ctx.measures(".go") else ""
        out = events(ctx, f"go test -json {careful()}{''.join(w + ' ' for w in words)}{measure}{' '.join(found)}")
        if measure:
            coverage.go(ctx, profile, _module(ctx))
        return out
    out, tags = Outcome(), "".join(f" {x}" for x in ctx.suite.tests if x.startswith("-"))
    for package in sorted({x.partition("::")[0] for x in only}):
        names = sorted({x.partition("::")[2].split("/")[0] for x in only if x.startswith(package + "::")} - {""})
        pattern = f" -run '^({'|'.join(names)})$'" if names else ""
        one = events(ctx, f"go test -json {careful()}-count=1{tags}{pattern} {package}")
        out.tests += one.tests
        out.broken = out.broken or one.broken
    return out


def careful() -> str:
    """The race detector, wherever there is a C compiler for it, and half the packages at a time: tests
    that measure time fail on a machine with nothing left for them."""
    race = "-race " if shutil.which("gcc") or shutil.which("cc") else ""
    return f"{race}-timeout 45m -p {max(2, (os.cpu_count() or 2) // 2)} "  # (Go's own ten minutes are one package's; the job has its limit)


FUZZ_S = 240          # for all targets of a suite together, on a pull request and on main
FUZZ_WHOLE_S = 2400   # and at night
FUZZ = re.compile(r"^func (Fuzz\w+)\(\w+ \*testing\.F\)", re.M)


def fuzz(ctx: Context, only: list[str] | None = None) -> Outcome:
    """Every fuzz target of the module, each for its share of the time. Its seeds run with the unit tests."""
    listed = ctx.shell("git ls-files '*_test.go'", limit=60).output.split()
    targets = sorted((f, name) for f in listed for name in FUZZ.findall((ctx.dir / f).read_text(errors="replace")))
    seconds = max(10, (FUZZ_WHOLE_S if ctx.whole else FUZZ_S) // max(1, len(targets)))
    out = Outcome()
    for f, name in targets:
        if only is not None and name not in only:
            continue
        package = "./" + f.rpartition("/")[0]
        command = f"go test {package} -run '^$' -fuzz '^{name}$' -fuzztime {seconds}s"
        done = ctx.shell(command, limit=seconds + 600)
        t = Test(id=name, name=f"{name}, for {seconds} s", seconds=done.seconds, file=ctx.rel(f), command=ctx.where() + command)
        if not done.ok:
            text = shell.clean(done.output)
            wrote = re.search(r"Failing input written to (\S+)", text)
            t.verdict, t.message = "failed", next((x.strip() for x in text.splitlines() if re.search(r"--- FAIL|panic:|_test\.go:\d+:", x)), "it failed")[:300]
            if wrote:
                entry = ctx.dir / package / wrote[1]
                t.message += f"\nThe input, to add to its seeds as {package}/{wrote[1]}:" + (f"\n{entry.read_text(errors='replace')[:600]}" if entry.is_file() else "")
            t.output = shell.tail(text, 60, 6000)
        out.tests.append(t)
    return out


def affected(ctx: Context, packages: list[str]) -> list[str]:
    """The packages that hold a changed file, and those that depend on one."""
    module, home = _module(ctx), ctx.rel(str(ctx.dir)) or "."
    changed = set()
    for f in ctx.related or []:
        inside = f if home == "." else f.removeprefix(home + "/")
        folder = inside.rpartition("/")[0]
        while folder and not list((ctx.dir / folder).glob("*.go")):  # testdata/, an embedded file's folder
            folder = folder.rpartition("/")[0]
        if inside in ("go.mod", "go.sum") or not folder and not list(ctx.dir.glob("*.go")):
            return packages
        changed.add(f"{module}/{folder}" if folder else module)
    listed = ctx.shell(["go", "list", "-test", "-f", '{{.ImportPath}}|{{join .Deps " "}}', "./..."], limit=300, keep=50_000_000)
    out = set()
    for line in listed.output.splitlines():
        name, _, deps = line.partition("|")
        name = name.split(" ")[0].removesuffix(".test").removesuffix("_test")
        if name in changed or changed & {d.split(" ")[0] for d in deps.split(" ")}:
            out.add(name)
    return [p for p in packages if p in out]


def events(ctx: Context, command: str) -> Outcome:
    done = ctx.shell(command, keep=200_000_000)  # the events are the report: none may be dropped
    tests: dict[str, Test] = {}
    said: dict[str, list[str]] = {}
    failed_packages: dict[str, bool] = {}
    build: list[str] = []
    for line in done.output.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            build.append(line)
            continue
        package, name, action = e.get("Package") or e.get("ImportPath", ""), e.get("Test"), e.get("Action")
        key = f"{package}::{name}" if name else package
        if action == "output":
            said.setdefault(key, []).append(e.get("Output", ""))
        elif action == "build-output":
            build.append(e.get("Output", "").rstrip("\n"))
        elif action in ("pass", "fail", "skip"):
            if not name:
                failed_packages[package] = action == "fail"
                continue
            t = Test(id=key, name=f"{package} {name}", seconds=float(e.get("Elapsed") or 0),
                     verdict={"pass": "passed", "fail": "failed", "skip": "skipped"}[action],
                     command=f"{ctx.where()}go test {package} -run '^{name.split('/')[0]}$'")
            tests[key] = t
    out = Outcome()
    module = _module(ctx)
    for key, t in tests.items():
        if t.verdict == "failed":
            text = "".join(said.get(key, []))
            at = AT.search(text)
            if at:
                folder = key.partition("::")[0].removeprefix(module).strip("/")
                t.file, t.line, t.message = ctx.rel(f"{folder}/{at.group(1)}" if folder else at.group(1)), int(at.group(2)), at.group(3)
            elif at := GO.search(text):
                t.message = at.group(1)
            t.output = shell.tail(text)
            t.message = t.message or "failed"
        # A parent fails because its subtest did: the subtest is the failure to report.
        if t.verdict == "failed" and any(k.startswith(key + "/") and x.verdict == "failed" for k, x in tests.items()):
            continue
        out.tests.append(t)
    for package, bad in failed_packages.items():
        if bad and not any(t.verdict == "failed" and t.id.startswith(package + "::") for t in out.tests):
            text = "".join(said.get(package, []))
            if "[build failed]" in text or build and not text.strip():
                out.broken = shell.tail("\n".join(build), 80, 8000)
                out.broken_command = f"{ctx.where()}go vet {package}"
            else:  # a panic outside a test, os.Exit, a time limit of the package
                unfinished = "".join("".join(v) for k, v in said.items() if k.startswith(package))
                out.tests.append(Test(id=f"{package}::", name=package, verdict="failed", message="the package's tests stopped before the end",
                                      output=shell.tail(unfinished), command=f"{ctx.where()}go test {package}"))
    if done.timed_out and not out.broken:  # what was going on is the news, not the lines that came before
        going = [k.partition("::")[2] for k in said if "::" in k and k not in tests]
        out.tests.append(Test(id="", name="the module's tests", verdict="timed-out", message="ran out of time" + (f" in {', '.join(going[:5])}" if going else ""),
                              output="".join("".join(said[k]) for k in said if k.partition("::")[2] in going)[-4000:]))
        return out
    if not done.ok and not out.broken and not any(t.verdict == "failed" for t in out.tests):
        out.broken = shell.tail("\n".join(build) or done.output, 80, 8000)
        out.broken_command = ctx.where() + command.replace(" -json", "")
    return out


def _module(ctx: Context) -> str:
    m = re.search(r"^module\s+(\S+)", (ctx.dir / "go.mod").read_text(), re.M) if (ctx.dir / "go.mod").is_file() else None
    return m.group(1) if m else ""
