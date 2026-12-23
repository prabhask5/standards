"""Rust: cargo-nextest, and the documentation's tests, which nextest leaves to cargo."""

from __future__ import annotations

import re
import shlex

from .. import shell
from . import Context, Outcome, Test, junit

CONFIG = """[profile.standards]
fail-fast = false
retries = 0
slow-timeout = {{ period = "60s", terminate-after = {periods} }}
[profile.standards.junit]
path = "junit.xml"
"""
PANIC = re.compile(r"panicked at ([^\s:]+):(\d+):\d+:\n?(.*)")


def flags(ctx: Context) -> str:
    """The features to test with: all of them, unless `tests` of the suite says which."""
    features = "" if any("features" in w for w in ctx.suite.tests) else " --all-features"
    return f"--workspace{features}{' --locked' if (ctx.dir / 'Cargo.lock').is_file() else ''}"


def run(ctx: Context, only: list[str] | None = None) -> Outcome:
    config = ctx.out / "nextest.toml"
    config.write_text(CONFIG.format(periods=5))
    report = ctx.dir / "target" / "nextest" / "standards" / "junit.xml"
    report.unlink(missing_ok=True)
    what, words = "", [w for w in ctx.suite.tests if w.startswith("-")]  # nextest's own, of a suite that says some
    if only is not None:
        doc = [x for x in only if x.startswith("doc ")]
        only = [x for x in only if not x.startswith("doc ")]
        what = " + ".join(f"(binary_id({b}) & test(={t}))" for b, _, t in (x.partition("::") for x in only))
    out = Outcome()
    if only is None or what:
        cmd = f"cargo nextest run {flags(ctx)} --profile standards --no-tests=pass --tool-config-file standards:{config}{''.join(' ' + w for w in words)}"
        if ctx.shard[1] > 1 and only is None:
            cmd += f" --partition hash:{ctx.shard[0]}/{ctx.shard[1]}"
        if ctx.related is not None and only is None:
            named = affected(ctx)
            if not named:
                return out
            cmd += f" -E {shlex.quote(' + '.join(f'rdeps(={n})' for n in named))}"
        if what:
            cmd += f" -E {shlex.quote(what)}"
        done = ctx.shell(cmd)
        if report.is_file():
            out.tests += parse(ctx, report, "".join(" " + w for w in words if "threads" not in w))
        # 100 is "tests failed"; anything else without a report is code that does not build.
        if not report.is_file() and not done.ok and "no tests to run" not in done.output:
            return Outcome(broken=shell.tail(done.output, 80, 8000), broken_command=f"{ctx.where()}cargo test --no-run")
    if (only is None and ctx.shard[0] == 1 and ctx.related is None and not any("ignored" in w for w in words)) or (only is not None and doc):
        out.tests += documentation(ctx)
    return out


def affected(ctx: Context) -> list[str]:
    """The workspace's packages that hold a changed file; every package when it is nobody's."""
    from .checks import metadata
    packages = {p["name"]: str(ctx.rel(p["manifest_path"]) or "").rpartition("/")[0] for p in metadata(ctx).get("packages", [])}
    out = set()
    for f in ctx.related or []:
        owner = max((n for n, d in packages.items() if not d or f.startswith(d + "/")), key=lambda n: len(packages[n]), default=None)
        if owner is None:
            return sorted(packages)
        out.add(owner)
    return sorted(out)


def parse(ctx: Context, report, words: str = "") -> list[Test]:
    tests = []
    for around, case, verdict, message, detail in junit.cases(report):
        binary, name = around[-1], case.get("name", "")
        output = "\n".join(x for x in (junit.text(case, "system-out"), junit.text(case, "system-err")) if x) or detail or ""
        t = Test(id=f"{binary}::{name}", name=f"{binary} {name}", seconds=float(case.get("time") or 0), verdict=verdict,
                 command=f"{ctx.where()}cargo nextest run{words} -E 'binary_id({binary}) & test(={name})'")
        if verdict == "failed":
            at = PANIC.search(output)
            if at:
                t.file, t.line = ctx.rel(at.group(1)), int(at.group(2))
                t.message = at.group(3).strip() or message
            t.message = t.message or message or "failed"
            t.output = shell.tail(output)
            if "timeout" in (message or "").lower():
                t.verdict = "timed-out"
        tests.append(t)
    return tests


def documentation(ctx: Context) -> list[Test]:
    """`cargo test --doc` as one test: it has no report to read, and rarely fails."""
    from .checks import metadata
    if not any("lib" in t["kind"] or "proc-macro" in t["kind"] for p in metadata(ctx).get("packages", []) for t in p["targets"]):
        return []
    command = f"cargo test --doc {flags(ctx)}{''.join(' ' + w for w in ctx.suite.tests if 'features' in w)}"
    done = ctx.shell(command)
    return [Test(id="doc tests", name="documentation examples", seconds=done.seconds,
                 verdict="passed" if done.ok else "failed", message=None if done.ok else "an example in the documentation fails",
                 output=None if done.ok else shell.tail(done.output), command=ctx.where() + command)]
