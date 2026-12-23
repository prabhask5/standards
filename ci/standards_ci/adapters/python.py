"""Python: pytest by its JUnit report, unittest by a small runner of our own."""

from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path

from .. import coverage, shell
from . import Context, Outcome, Test, junit

RUNNER = Path(__file__).resolve().parent / "unittest_runner.py"
AT = re.compile(r'File "([^"]+)", line (\d+)')


def pytest(ctx: Context, only: list[str] | None = None) -> Outcome:
    report = ctx.out / "pytest.xml"
    report.unlink(missing_ok=True)
    python = "python3" if ctx.container else sys.executable
    command = [python, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={report}", "-o", "junit_family=xunit1", *(only if only is not None else ctx.suite.tests)]
    measure = only is None and ctx.measures(".py")
    done = ctx.shell(command, env=coverage.python_env(ctx) if measure else {})
    if measure:
        coverage.python(ctx)
    if done.code == 5:  # no tests
        return Outcome()
    try:
        found = list(junit.cases(report))
    except (OSError, junit.ET.ParseError):
        return Outcome(broken=shell.tail(done.output, 80, 8000), broken_command=f"{ctx.where()}python3 -m pytest")
    tests = []
    for _, case, verdict, message, detail in found:
        file, line = case.get("file"), case.get("line")
        cls = (case.get("classname") or "").rpartition(".")[2]
        parts = [file or "", *([cls] if cls and file and cls != Path(file).stem else []), case.get("name", "")]
        ident = "::".join(p for p in parts if p)
        tests.append(Test(id=ident, name=ident, seconds=float(case.get("time") or 0), verdict=verdict, file=ctx.rel(file),
                          line=int(line) + 1 if line else None, message=message if verdict == "failed" else None,
                          output=shell.tail(detail) if verdict == "failed" and detail else None,
                          command=f"{ctx.where()}python3 -m pytest {shlex.quote(ident)}"))
    return Outcome(tests=tests)


def affected(ctx: Context) -> list[str]:
    """The test modules that changed, or that name a module (or a script) that did. None is named when
    something else changed than Python: then all of them may depend on it, and all are returned."""
    tests = sorted((ctx.dir / home(ctx)).glob("test_*.py"))
    code = [f for f in ctx.related or [] if not f.endswith(".md")]
    stems = {Path(f).stem if Path(f).stem != "__init__" else Path(f).parent.name for f in code}
    if any(not f.endswith(".py") for f in code):
        return [t.stem for t in tests]
    return [t.stem for t in tests if t.stem in stems or any(re.search(rf"\b{re.escape(s)}\b", t.read_text(errors="replace")) for s in stems)]


def home(ctx: Context) -> str:
    """Where the suite's tests are: tests/, or the folder `tests` names."""
    return ctx.suite.tests[0].rstrip("/") if ctx.suite.tests else "tests"


def unittest(ctx: Context, only: list[str] | None = None) -> Outcome:
    report = ctx.out / "unittest.json"
    report.unlink(missing_ok=True)
    measure = only is None and ctx.measures(".py")
    if only is None and ctx.related is not None:
        only = affected(ctx)
        if not only:
            return Outcome()
    done = ctx.shell([sys.executable, str(RUNNER), str(report), home(ctx), *(only or [])], env=coverage.python_env(ctx) if measure else {})
    if measure:
        coverage.python(ctx)
    try:
        data = json.loads(report.read_text())
    except (OSError, ValueError):
        return Outcome(broken=shell.tail(done.output, 80, 8000), broken_command=f"{ctx.where()}python3 -m unittest discover -s {home(ctx)}")
    tests = []
    for r in data:
        t = Test(id=r["id"], name=r["id"], seconds=r["seconds"], verdict=r["verdict"], command=f"{ctx.where()}python3 -m unittest {home(ctx).replace('/', '.')}.{r['id']}")
        if r["verdict"] == "failed":
            text = r["detail"]
            for file, line in reversed(AT.findall(text)):
                rel = ctx.rel(file)
                if rel and not rel.startswith("/"):
                    t.file, t.line = rel, int(line)
                    break
            t.message = next((x for x in reversed(text.strip().splitlines()) if x.strip()), "failed")[:300]
            t.output = shell.tail(text)
        tests.append(t)
    return Outcome(tests=tests)
