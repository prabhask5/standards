"""JavaScript and TypeScript: Vitest, Jest, node:test and Playwright.

A project says how its tests are run in a script of its package.json (`test`, or the suite's
`script`). The part before the runner (`svelte-kit sync && …`) is run as it is; the runner itself is
called with the report this module reads.
"""

from __future__ import annotations

import concurrent.futures
import glob
import json
import os
import re
import shlex
import shutil
from pathlib import Path

from .. import changes, coverage, shell
from . import Context, Outcome, Test, junit

STACK = re.compile(r"(?:file://)?((?:/|\./|\w)[^\s():]*\.[cm]?[jt]sx?):(\d+)(?::\d+)?")
CODE = (".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".svelte")
RUNNERS = {"vitest": "vitest", "jest": "jest", "playwright": "playwright", "node-test": "node"}


def script(ctx: Context, runner: str, default: str) -> tuple[list[str], list[str]]:
    """The project's script for this suite: (commands before the runner, the runner's own words)."""
    try:
        scripts = json.loads((ctx.dir / "package.json").read_text()).get("scripts", {})
    except (OSError, ValueError):
        scripts = {}
    name = getattr(ctx.suite, "script", None)
    text = scripts.get(name, "") if name else ""
    if not name:
        want = RUNNERS[runner]
        for key in ("test:e2e", "e2e", "test", "test:unit") if runner == "playwright" else ("test", "test:unit", "unit"):
            if re.search(rf"(^|\s|&){want}\b", scripts.get(key, "")):
                text = scripts[key]
                break
    text = text or default
    parts = [p.strip() for p in text.split("&&")]
    at = next((i for i, p in enumerate(parts) if RUNNERS[runner] in shlex.split(p)), len(parts) - 1)
    words = shlex.split(parts[at])
    while words and re.match(r"^[A-Za-z_]\w*=", words[0]):  # TZ=UTC vitest run
        name_, _, value = words.pop(0).partition("=")
        ctx.env[name_] = value
    return parts[:at], words


def prepare(ctx: Context, before: list[str]) -> Outcome | None:
    """The commands a script has before its runner: the repository's own; a failure is its own."""
    ctx.env["PATH"] = os.pathsep.join([str(ctx.dir / "node_modules" / ".bin"), str(ctx.root / "node_modules" / ".bin"),
                                       ctx.env.get("PATH", os.environ.get("PATH", ""))])
    for command in before:
        done = ctx.shell(command)
        if not done.ok:
            return Outcome(broken=shell.tail(done.output, 80, 8000), broken_command=ctx.where() + command)
    return None


def place(ctx: Context, text: str, prefer: str | None = None) -> tuple[str | None, int | None]:
    """The first line of a stack in the repository's own files (the test's own file before others)."""
    found = []
    for m in STACK.finditer(text):
        rel = ctx.rel(m.group(1))
        if rel and not rel.startswith("/") and "node_modules" not in rel:
            found.append((rel, int(m.group(2))))
    for rel, line in found:
        if prefer and rel == prefer:
            return rel, line
    return found[0] if found else (prefer, None)


def vitest(ctx: Context, only: list[str] | None = None) -> Outcome:
    before, words = script(ctx, "vitest", "vitest run")
    if "run" not in words:
        words.insert(words.index("vitest") + 1, "run")
    return jest_like(ctx, before, words, only, lambda report: ["--reporter=default", "--reporter=json", f"--outputFile.json={report}"],
                     "vitest run")


def jest(ctx: Context, only: list[str] | None = None) -> Outcome:
    before, words = script(ctx, "jest", "jest")
    return jest_like(ctx, before, words, only, lambda report: ["--json", f"--outputFile={report}"], "jest")


def jest_like(ctx: Context, before, words, only, reporter, alone: str) -> Outcome:
    bad = prepare(ctx, before)
    if bad:
        return bad
    config = [w for i, w in enumerate(words) if w.startswith(("--config", "--project")) or i and words[i - 1] in ("--config", "--project")]
    out = Outcome()
    batches: list[list[str]] = [[]]
    if ctx.shard[1] > 1 and only is None:
        batches = [[f"--shard={ctx.shard[0]}/{ctx.shard[1]}"]]
    if ctx.related is not None and only is None and alone.startswith("vitest"):
        files = [os.path.relpath(ctx.root / f, ctx.dir) for f in ctx.related if STACK.match(f + ":1")]
        if len(files) == len(ctx.related):  # data or configuration changed: everything may depend on it
            at = words.index("vitest") + 1
            words = [*words[:at], "related", *[w for w in words[at:] if w != "run"], "--run", *files]
    if only is not None:  # one call for each test: a name is only unique inside its file
        batches = []
        for x in only:
            file, _, name = x.partition("::")
            batches.append([file, *(["-t", f"^{re.escape(name)}$"] if name else [])])
    # Vitest measures through a package a project may not have; none is installed for it.
    measure = only is None and alone.startswith("vitest") and ctx.measures(*CODE) and any(
        (d / "node_modules/@vitest" / p).exists() for d in (ctx.dir, ctx.root) for p in ("coverage-v8", "coverage-istanbul"))
    if measure:
        words = [*words, "--coverage.enabled", "--coverage.reporter=json", f"--coverage.reportsDirectory={ctx.out / 'cover'}",
                 *(f"--coverage.thresholds.{x}=0" for x in ("lines", "functions", "branches", "statements"))]
    for i, extra in enumerate(batches):
        report = ctx.out / f"report-{i}.json"
        report.unlink(missing_ok=True)
        done = ctx.shell([*words, *extra, *reporter(report)])
        try:
            data = json.loads(report.read_text())
        except (OSError, ValueError):
            return Outcome(tests=out.tests, broken=shell.tail(done.output, 80, 8000), broken_command=ctx.where() + shlex.join(words))
        for f in data.get("testResults", []):
            path = ctx.rel(f.get("name")) or "?"
            inside = os.path.relpath(ctx.root / path, ctx.dir)
            cases = f.get("assertionResults", [])
            if not cases and f.get("status") == "failed":
                text = shell.clean(f.get("message") or "")
                file, line = place(ctx, text, path)
                out.tests.append(Test(id=inside, name=path, verdict="failed", file=file, line=line, message=first(text) or "the file failed to load",
                                      output=shell.tail(text), command=f"{ctx.where()}{shlex.join(['npx', *alone.split(), *config, inside])}"))
            for c in cases:
                if only is not None and c.get("status") not in ("passed", "failed"):
                    continue  # the file's other tests, which the name left out
                name = " ".join([*c.get("ancestorTitles", []), c.get("title", "")]).strip()
                t = Test(id=f"{inside}::{name}", name=f"{path} › {name}", seconds=float(c.get("duration") or 0) / 1000, file=path,
                         verdict={"passed": "passed", "failed": "failed"}.get(c.get("status"), "skipped"),
                         command=f"{ctx.where()}{shlex.join(['npx', *alone.split(), *config, inside, '-t', name])}")
                if t.verdict == "failed":
                    text = shell.clean("\n".join(c.get("failureMessages") or []))
                    t.file, t.line = place(ctx, text, path)
                    t.message, t.output = said(text) or "failed", shell.tail(text)
                out.tests.append(t)
        if not done.ok and not any(t.verdict == "failed" for t in out.tests):
            # An error outside any test (an unhandled rejection), which the runner fails for.
            out.tests.append(Test(id="", name=f"{alone.split()[0]}: an error outside the tests", verdict="failed",
                                  message=first(shell.tail(done.output, 12)), output=shell.tail(done.output),
                                  command=ctx.where() + shlex.join(words)))
    if measure:
        coverage.istanbul(ctx, ctx.out / "cover" / "coverage-final.json")
    return out


def first(text: str) -> str:
    return next((x.strip() for x in text.splitlines() if x.strip()), "")[:300]


COMPARED = re.compile(r"^\s*((?:Expected|Received)[\w ]*: +\S.*)$", re.M)
CHANGED = re.compile(r"^([-+]) (?!Expected|Received)\s*(\S.*?),?$", re.M)
WAITED = re.compile(r"^\s*- (waiting for .+|locator resolved to .+)$", re.M)


def said(text: str) -> str:
    """What a failed assertion of Playwright, Vitest or Jest says, short enough for a list: its first line is
    often only what was compared how ("expect(received).toEqual(expected)"), so what it was and what it should
    have been come with it, what the page was waited for, and the error after a time limit's."""
    head = first(text)
    rest = text[text.find(head) + len(head):] if head else ""
    out = [head]
    if re.match(r"Test timeout|Tearing down", head):
        out.append(next((x.strip() for x in rest.splitlines() if re.match(r"\s*(Error|TimeoutError): ", x)), ""))
    pair = [re.sub(r"\s+", " ", m).strip() for m in COMPARED.findall(rest)][:2]
    if not pair:
        changed = [(a, b) for a, b in CHANGED.findall(rest) if re.search(r"\w", b) and not re.fullmatch(r"(Array|Object) [\[{][\]}]?", b)]
        pair = [f"{word}: " + ", ".join(some) for word, sign in (("Expected", "-"), ("Received", "+"))
                if (some := [b for a, b in changed if a == sign][:3])]
    out += pair or WAITED.findall(rest)[:1]
    return "\n".join(x[:300] for x in out if x)[:700]


def _compared(text: str) -> str:
    """What an assertion of Node's compared, where both are short: its first line only says that they
    are not equal. It prints them among the error's fields."""
    got, wanted = (re.search(rf"^ +{side}: (?P<it>['\"`\w\[{{].{{0,80}}?),?$", text, re.M) for side in ("actual", "expected"))
    if not got or not wanted or any(m["it"][-1] in "{[(" for m in (got, wanted)):
        return ""
    return f"expected {wanted['it']}, got {got['it']}"


def node_test(ctx: Context, only: list[str] | None = None) -> Outcome:
    """node:test's reports do not say which file a test is in, so each file is run by itself, as
    many at once as there are processors (node starts a process for each file anyway)."""
    before, words = script(ctx, "node-test", 'node --test "tests/**/*.test.*js"')
    bad = prepare(ctx, before)
    if bad:
        return bad
    options = [w for w in words[1:] if w.startswith("-") and w != "--test"]
    patterns = [w for w in words[1:] if not w.startswith("-")] or ["**/*.test.*js"]
    files = sorted({f for p in patterns for f in glob.glob(p, root_dir=ctx.dir, recursive=True)
                    if "node_modules" not in f and (ctx.dir / f).is_file()})
    if ctx.related is not None:
        files = changes.importers(ctx.root, ctx.dir, files, ctx.related)
    jobs: list[tuple[str, list[str]]] = [(f, []) for f in (ctx.pick(files) if ctx.pick else files)]
    if only is not None:
        jobs = []
        for x in only:
            file, _, name = x.partition("::")
            jobs.append((file, [f"--test-name-pattern=/^{re.escape(name).replace('/', chr(92) + '/')}$/"] if name else []))
    if not jobs:
        return Outcome()

    measure = only is None and ctx.measures(*CODE)

    def one(i: int, file: str, extra: list[str]) -> list[Test]:
        report = ctx.out / f"node-{i}.xml"
        if measure:
            extra = [*extra, "--experimental-test-coverage", "--test-reporter=lcov", f"--test-reporter-destination={ctx.out / f'node-{i}.lcov'}"]
        done = ctx.shell(["node", "--test", *options, *extra, "--test-reporter=spec", "--test-reporter-destination=stdout",
                          "--test-reporter=junit", f"--test-reporter-destination={report}", file])
        path = ctx.rel(file) or file
        tests: list[Test] = []
        try:
            found = list(junit.cases(report))
        except (OSError, junit.ET.ParseError):
            found = []
        for around, case, verdict, message, detail in found:
            name = case.get("name", "")
            if name in (file, str(ctx.dir / file)):  # node reports a file that fails to load as a test
                name = ""
            if only is not None and verdict == "skipped":
                continue
            full = " ".join([*around, name]).strip()
            alone = ["node", "--test", *options, *([f"--test-name-pattern={name}"] if name else []), file]
            t = Test(id=f"{file}::{name}" if name else file, name=f"{path} › {full}" if full else path,
                     seconds=float(case.get("time") or 0), verdict=verdict, file=path, command=ctx.where() + shlex.join(alone))
            if verdict == "failed":
                text = shell.clean(detail or "")
                t.file, t.line = place(ctx, text, path)
                t.message = _compared(text) or first(message or "") or first(text) or "failed"
                t.output = shell.tail(text) if name else shell.tail(done.output)
            tests.append(t)
        if not done.ok and not any(t.verdict == "failed" for t in tests):
            tests.append(Test(id=file, name=path, verdict="timed-out" if done.timed_out else "failed", file=path, seconds=done.seconds,
                              message="the file did not run to its end", output=shell.tail(done.output),
                              command=ctx.where() + shlex.join(["node", "--test", *options, file])))
        return tests

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, os.cpu_count() or 1)) as pool:
        results = list(pool.map(lambda x: one(x[0], *x[1]), enumerate(jobs)))
    if measure:
        for p in sorted(ctx.out.glob("node-*.lcov")):
            coverage.lcov(ctx, p)
    return Outcome(tests=[t for r in results for t in r])


def playwright(ctx: Context, only: list[str] | None = None) -> Outcome:
    before, words = script(ctx, "playwright", "playwright test")
    bad = prepare(ctx, before)
    if bad:
        return bad
    if "test" not in words:
        words.insert(words.index("playwright") + 1, "test")
    report = ctx.out / "playwright.json"
    report.unlink(missing_ok=True)
    # Its own retries are off: a retry is this program's, and is said as one.
    extra = ["--retries=0", "--reporter=list,json"]
    if shutil.which("xvfb-run") and not os.environ.get("DISPLAY"):  # headless Firefox on Linux has no WebGL
        words = ["xvfb-run", "-a", *words]
    for d in getattr(ctx.suite, "projects", []) or []:
        extra.append(f"--project={d}")
    mine: set[tuple[str, str]] = set()
    if only is None and ctx.shard[1] > 1:
        part, mine, bad = _part(ctx, words, extra[2:])
        if bad:
            return bad
        extra.append(part)
    if only is not None:
        by_project: dict[str, list[str]] = {}
        for x in only:
            where, _, project = x.partition("@")
            by_project.setdefault(project, []).append(where)
        out = Outcome()
        for project, places in by_project.items():
            one = _playwright(ctx, [*words, *extra[:2], f"--output={ctx.out / 'traces' / (project or 'all')}", *([f"--project={project}"] if project else []), *places], report)
            out.tests += one.tests
            out.broken = out.broken or one.broken
        return out
    out = _playwright(ctx, [*words, *extra, f"--output={ctx.out / 'traces' / 'first'}"], report)
    # Playwright passes over a line of the list that it finds no test for. A part that did so must not pass.
    lost = sorted(mine - {(t.id.rpartition("@")[2], t.id.rpartition("@")[0].rpartition(":")[0]) for t in out.tests})
    if lost and not out.broken:
        out.broken, out.broken_command = "Playwright did not run what it had listed: " + ", ".join(f"{f} [{p}]" for p, f in lost), ctx.where() + shlex.join(words)
    return out


def _part(ctx: Context, words: list[str], projects: list[str]) -> tuple[str, set[tuple[str, str]], Outcome | None]:
    """What makes Playwright run this job's part, and the files of it, by project. Its own `--shard` counts tests,
    and WebKit takes several times as long for one as Chromium: a part took 41 minutes beside others of 16. So the
    files are shared out by how long they took. A file's tests stay together, in their order, in every project. Where
    a suite runs each test by itself, or this Playwright takes no list, it is `--shard`."""
    count = f"--shard={ctx.shard[0]}/{ctx.shard[1]}", set(), None
    if ctx.pick is None or "--test-list " not in ctx.shell([*words, "--help"], limit=120).output:
        return count
    file = ctx.out / "listed.json"
    file.unlink(missing_ok=True)
    done = ctx.shell([*words, *projects, "--list", "--reporter=json"], env={"PLAYWRIGHT_JSON_OUTPUT_NAME": str(file), "CI": "1", "FORCE_COLOR": "0"})
    try:
        data = json.loads(file.read_text())
    except (OSError, ValueError):
        # (Not `--shard` instead: the other parts may have read it, and some tests would run in none.)
        return "", set(), Outcome(broken=shell.tail(done.output, 80, 8000), broken_command=ctx.where() + shlex.join([*words, "--list"]))
    if data.get("errors") or data.get("config", {}).get("fullyParallel"):
        return count  # (a file that does not load is said by the run itself)
    base = Path(data["config"].get("rootDir") or ctx.dir)
    units: dict[str, list[str]] = {}
    where: dict[str, tuple[str, str, str]] = {}
    for _, spec, t in _specs(data):
        project, inside = t.get("projectName", ""), _inside(ctx, base, spec["file"])[1]
        unit = f"[{project}] {inside}"
        units.setdefault(unit, []).append(f"{inside}:{spec['line']}@{project}")
        where[unit] = project, inside, spec["file"]
    picked = [where[u] for u in ctx.pick(sorted(units), units)]
    listed = ctx.out / "part.txt"
    listed.write_text("".join(f"[{p}] › {f}\n" if p else f"{f}\n" for p, _, f in picked) or "# nothing is left for this part\n")
    return f"--test-list={listed}", {(p, i) for p, i, _ in picked}, None


def _inside(ctx: Context, base: Path, spec_file: str) -> tuple[str, str]:
    """A test's file as the repository has it, and as the suite's directory does."""
    file = ctx.rel(str(base / spec_file)) or spec_file
    return file, os.path.relpath(ctx.root / file, ctx.dir)


def _specs(data: dict):
    """Every test of Playwright's report: the titles around it, its place, and it in one project."""
    def walk(suite, around):
        for s in suite.get("suites", []):
            yield from walk(s, [*around, s.get("title", "")])
        for spec in suite.get("specs", []):
            for t in spec.get("tests", []):
                yield around, spec, t

    for top in data.get("suites", []):
        yield from walk(top, [])


def _playwright(ctx: Context, command: list[str], report: Path) -> Outcome:
    report.unlink(missing_ok=True)
    done = ctx.shell(command, env={"PLAYWRIGHT_JSON_OUTPUT_NAME": str(report), "CI": "1", "FORCE_COLOR": "0"})
    try:
        data = json.loads(report.read_text())
    except (OSError, ValueError):
        return Outcome(broken=shell.tail(done.output, 80, 8000), broken_command=ctx.where() + shlex.join(command))
    base = Path(data.get("config", {}).get("rootDir") or ctx.dir)
    out = Outcome()
    for around, spec, t in _specs(data):
        file, inside = _inside(ctx, base, spec["file"])
        result = (t.get("results") or [{}])[-1]
        status = result.get("status") or "skipped"
        project = t.get("projectName", "")
        name = " › ".join(x for x in [*around, spec.get("title", "")] if x)
        expected = t.get("status") in ("expected", "flaky")
        verdict = "skipped" if status == "skipped" else "passed" if expected else "timed-out" if status == "timedOut" else "failed"
        test = Test(id=f"{inside}:{spec['line']}@{project}", name=f"{file} › {name}" + (f" [{project}]" if project else ""),
                    seconds=float(result.get("duration") or 0) / 1000, verdict=verdict, file=file, line=spec.get("line"),
                    command=f"{ctx.where()}npx playwright test {inside}:{spec['line']}" + (f" --project={shlex.quote(project)}" if project else ""))
        if verdict in ("failed", "timed-out"):
            errors = "\n\n".join(shell.clean(e.get("message") or e.get("value") or "") for e in result.get("errors", []))
            at = next((e["location"] for e in result.get("errors", []) if e.get("location")), None)
            if at:
                test.file, test.line = ctx.rel(at["file"]), at["line"]
            test.message, test.output = said(errors) or status, shell.tail(errors)
        out.tests.append(test)
    if data.get("errors") and not out.tests:
        # A server of the tests that did not start is only "exit code 1" in the report. What it said is in the output.
        servers = re.findall(r"^\[WebServer\] .*$", shell.clean(done.output), re.M)
        out.broken = shell.tail("\n".join([shell.clean(e.get("message", "")) for e in data["errors"]] + servers[-40:]), 80, 8000)
        out.broken_command = ctx.where() + shlex.join(command)
    return out
