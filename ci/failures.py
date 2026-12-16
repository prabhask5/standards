"""Which tests failed, from a test runner's output: each with its name, its own lines and the
command that runs it alone.

The error lines `run_stage.error_lines` picks are any line that looks like an error, which in a
test run's output is often the program under test logging an error on purpose (moi's `unit`, a
real run: the twelve lines shown were `moi: error: …` from tests that passed, while the one that
failed was 4,400 lines further down). An agent or a person reading the result then fixes what it
was shown and pushes again, one failure at a time. So each runner's own report of its failures is
read instead, every failure is kept, and each comes with the command that reproduces it.

Standard library only (this runs on every runner before any setup). Runners recognised:
cargo test (libtest), cargo-nextest, go test, Playwright, Vitest/Jest, pytest, unittest,
node:test and GoogleTest/CTest.
"""

from __future__ import annotations

import re
import shlex

MAX_TESTS = 100
MAX_LINES = 12
MAX_LINE = 300

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")
TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T[\d:.]+Z ")  # GitHub's, one space: indentation is meaning


def clean(line: str) -> str:
    return TIMESTAMP.sub("", ANSI.sub("", line)).rstrip("\n").rstrip()


def q(text: str) -> str:
    return shlex.quote(text)


class Found:
    def __init__(self) -> None:
        self.tests: list[dict] = []
        self.seen: set[str] = set()

    def add(self, name: str, where: str, repro: str, lines: list[str]) -> dict | None:
        key = f"{where}::{name}"
        if key in self.seen:
            # named again (libtest's `test x ... FAILED`, then its `---- x stdout ----`): the
            # later mention carries the lines
            entry = next(t for t in self.tests if f"{t['where']}::{t['name']}" == key)
            for line in lines:
                self.more(entry, line)
            return entry
        if len(self.tests) >= MAX_TESTS:
            return None
        self.seen.add(key)
        entry = {"name": name, "where": where, "repro": repro,
                 "lines": [l.strip()[:MAX_LINE] for l in lines if l.strip()][:MAX_LINES]}
        self.tests.append(entry)
        return entry

    def more(self, entry: dict | None, line: str) -> None:
        if entry is not None and line.strip() and len(entry["lines"]) < MAX_LINES:
            entry["lines"].append(line.strip()[:MAX_LINE])


# --- cargo test (libtest) -------------------------------------------------------------------
# `     Running tests/backup.rs (target/debug/deps/backup-1a2b)` names the binary of what follows;
# `---- name stdout ----` opens a failure's own output; `failures:` lists them again at the end.
CARGO_RUNNING = re.compile(r"^\s*Running (unittests )?(\S+) \(([^)]+)\)")
CARGO_DOCTESTS = re.compile(r"^\s*Doc-tests (\S+)")
CARGO_FAIL_HEAD = re.compile(r"^---- (.+?) stdout ----$")
CARGO_FAILED_LINE = re.compile(r"^test (\S+) \.\.\. FAILED$")


def cargo_target(source: str, unittests: bool) -> str:
    """The cargo option that selects the binary a `Running` line names."""
    if source.endswith("src/lib.rs"):
        return "--lib"
    if unittests and "/bin/" in source:
        return f"--bin {source.rsplit('/', 1)[-1].removesuffix('.rs')}"
    if unittests and source.endswith("src/main.rs"):
        return "--bins"
    name = source.rsplit("/", 1)[-1].removesuffix(".rs")
    if name == "main":  # tests/suite/main.rs: the binary is named after its directory
        name = source.rstrip("/").rsplit("/", 2)[-2]
    return f"--test {name}"


def cargo(lines: list[str], found: Found) -> None:
    target, where = "", ""
    current = None
    in_block = False
    for line in lines:
        m = CARGO_RUNNING.match(line)
        if m:
            target, where, current, in_block = cargo_target(m.group(2), bool(m.group(1))), m.group(2), None, False
            continue
        m = CARGO_DOCTESTS.match(line)
        if m:
            target, where, current, in_block = "--doc", f"doc-tests {m.group(1)}", None, False
            continue
        m = CARGO_FAIL_HEAD.match(line)
        if m:
            name = m.group(1)
            repro = f"cargo test {target} -- --exact {q(name)}" if target != "--doc" else f"cargo test --doc {q(name)}"
            current, in_block = found.add(name, where, repro, []), True
            continue
        if in_block:
            if line.startswith("---- ") or line.strip() in ("failures:", "successes:"):
                in_block = line.startswith("---- ")
                if not in_block:
                    current = None
                continue
            found.more(current, line)
            continue
        m = CARGO_FAILED_LINE.match(line)
        if m and target:  # a failure whose output was captured nowhere else (`--nocapture`)
            name = m.group(1)
            found.add(name, where, f"cargo test {target} -- --exact {q(name)}", [])


# --- cargo-nextest ----------------------------------------------------------------------------
NEXTEST_FAIL = re.compile(r"^\s*(?:FAIL|TIMEOUT|SIGSEGV|SIGABRT|LEAK-FAIL) \[\s*[\d.]+s\] (\S+)(?: (\S+))?\s*$")


def nextest(lines: list[str], found: Found) -> None:
    for i, line in enumerate(lines):
        m = NEXTEST_FAIL.match(line)
        if m:
            binary, name = (m.group(1), m.group(2)) if m.group(2) else ("", m.group(1))
            found.add(name, binary, f"cargo nextest run --no-fail-fast -E {q(f'test(={name})')}", lines[i + 1:i + 1 + MAX_LINES])


# --- go test --------------------------------------------------------------------------------
GO_FAIL = re.compile(r"^(\s*)--- FAIL: (\S+) \(")
GO_PKG = re.compile(r"^(?:FAIL|ok)\s+(\S+)\s")


def go(lines: list[str], found: Found) -> None:
    pending: list[tuple[str, list[str]]] = []
    for i, line in enumerate(lines):
        m = GO_FAIL.match(line)
        if m:
            indent, name = m.group(1), m.group(2)
            body = []
            for nxt in lines[i + 1:i + 1 + 40]:
                if GO_FAIL.match(nxt) or GO_PKG.match(nxt) or nxt.startswith("=== ") or not nxt.startswith(indent + " "):
                    break
                body.append(nxt)
            pending.append((name, body))
            continue
        m = GO_PKG.match(line)
        if m and line.startswith("FAIL"):
            pkg = m.group(1)
            for name, body in pending:
                # a parent that failed only because a subtest did is not a failure of its own
                if "/" not in name and any(p.startswith(name + "/") for p, _ in pending):
                    continue
                pattern = "^" + "$/^".join(re.escape(part) for part in name.split("/")) + "$"
                found.add(name, pkg, f"go test -run {q(pattern)} {pkg}", body)
            pending = []
    for name, body in pending:  # output cut before the package's FAIL line
        found.add(name, "", f"go test -run {q('^' + re.escape(name.split('/')[0]) + '$')} ./...", body)


# --- Playwright -----------------------------------------------------------------------------
# `  1) [chromium] › tests/e2e/app.spec.ts:12:3 › suite › title ───────` (list and line reporters)
PW_HEAD = re.compile(r"^\s*\d+\) (?:\[([^\]]+)\] › )?(\S+?):(\d+):\d+ › (.+?)\s*─*\s*$")
PW_END = re.compile(r"^\s*(\d+) (failed|flaky|passed|skipped|did not run)\b")


def playwright(lines: list[str], found: Found) -> None:
    current = None
    for line in lines:
        m = PW_HEAD.match(line)
        if m:
            project, file, ln, title = m.groups()
            repro = f"npx playwright test {file}:{ln}" + (f" --project={q(project)}" if project else "")
            name = (f"[{project}] " if project else "") + title.strip()
            current = found.add(name, f"{file}:{ln}", repro, [])
            continue
        if PW_END.match(line):
            current = None
            continue
        if current is not None and line.strip() and not line.strip().startswith(("at ", "Error Context:", "attachment #")):
            found.more(current, line)


# --- Vitest / Jest ---------------------------------------------------------------------------
VITEST_FAIL = re.compile(r"^\s*(?:FAIL|×|✗)\s+(\S+\.(?:[cm]?[jt]sx?|svelte|vue))\s+>\s+(.+?)(?:\s+\d+m?s)?$")
JEST_FILE = re.compile(r"^\s*FAIL\s+(\S+\.(?:[cm]?[jt]sx?))\s*$")
JEST_TEST = re.compile(r"^\s*● (.+?) › (.+)$")


def vitest(lines: list[str], found: Found) -> None:
    jest_file = ""
    for i, line in enumerate(lines):
        m = VITEST_FAIL.match(line)
        if m:
            file, title = m.group(1), m.group(2).strip()
            last = title.split(" > ")[-1]
            found.add(title, file, f"npx vitest run {q(file)} -t {q(last)}", lines[i + 1:i + 1 + 8])
            continue
        m = JEST_FILE.match(line)
        if m:
            jest_file = m.group(1)
            continue
        m = JEST_TEST.match(line)
        if m and jest_file:
            title = f"{m.group(1)} › {m.group(2)}"
            found.add(title, jest_file, f"npx jest {q(jest_file)} -t {q(m.group(2))}", lines[i + 1:i + 1 + 8])


# --- pytest / unittest -----------------------------------------------------------------------
PYTEST_FAILED = re.compile(r"^(?:FAILED|ERROR) (\S+?\.py::\S+)(?: - (.*))?$")
UNITTEST_FAIL = re.compile(r"^(?:FAIL|ERROR): (\w+) \(([\w.]+)\)")


def python(lines: list[str], found: Found) -> None:
    for i, line in enumerate(lines):
        m = PYTEST_FAILED.match(line)
        if m:
            node = m.group(1)
            found.add(node.split("::", 1)[1], node.split("::", 1)[0], f"python3 -m pytest {q(node)}",
                      [m.group(2)] if m.group(2) else [])
            continue
        m = UNITTEST_FAIL.match(line)
        if m:
            test, where = m.group(1), m.group(2)
            dotted = where if where.endswith("." + test) else f"{where}.{test}"
            body = [l for l in lines[i + 1:i + 1 + 30] if not set(l.strip()) <= set("-=")]
            found.add(test, where.rsplit(".", 1)[0] if where.endswith("." + test) else where,
                      f"python3 -m unittest {q(dotted)}", body[-MAX_LINES:])


# --- node:test ------------------------------------------------------------------------------
NODE_NOT_OK = re.compile(r"^\s*not ok \d+ - (.+)$")
NODE_SPEC_FAIL = re.compile(r"^\s*✖ (.+?) \([\d.]+m?s\)$")


def node_test(lines: list[str], found: Found) -> None:
    for i, line in enumerate(lines):
        m = NODE_NOT_OK.match(line) or NODE_SPEC_FAIL.match(line)
        if m:
            name = m.group(1).strip()
            if name.startswith("tests/") or name in ("failing tests:",):
                continue  # a file's own line, or the heading of the repeat at the end
            found.add(name, "", f"node --test --test-name-pattern={q('^' + re.escape(name) + '$')}",
                      lines[i + 1:i + 1 + 8])


# --- GoogleTest / CTest ----------------------------------------------------------------------
GTEST_FAILED = re.compile(r"^\[\s+FAILED\s+\] (\w[\w/]*\.\w[\w/]*)(?: \(|,|$)")
CTEST_FAILED = re.compile(r"^\s*\d+ - (\S+) \((Failed|Timeout|SEGFAULT|Subprocess aborted|Exception)\)")


def gtest(lines: list[str], found: Found) -> None:
    for i, line in enumerate(lines):
        m = GTEST_FAILED.match(line) or CTEST_FAILED.match(line)
        if m:
            name = m.group(1)
            body = []
            for prev in reversed(lines[max(0, i - 30):i]):  # GoogleTest prints a failure before its FAILED line
                if prev.startswith("[ RUN      ]"):
                    break
                body.insert(0, prev)
            found.add(name, "", f"ctest --output-on-failure -R {q('^' + re.escape(name) + '$')}", body[-MAX_LINES:])


PARSERS = (cargo, nextest, go, playwright, vitest, python, node_test, gtest)


def failed_tests(log: list[str]) -> list[dict]:
    """Every failed test the output names, in the order they appear, each at most once."""
    lines = [clean(l) for l in log]
    found = Found()
    for parse in PARSERS:
        parse(lines, found)
    return found.tests


def as_text(tests: list[dict], limit: int = 50) -> str:
    """The failures as plain text: a line per test with the command that runs it alone, then
    its lines. What an annotation and a job summary show."""
    out = []
    for t in tests[:limit]:
        out.append(f"✗ {t['name']}" + (f"  ({t['where']})" if t["where"] else ""))
        out.append(f"  $ {t['repro']}")
        out += [f"    {l}" for l in t["lines"][:6]]
    if len(tests) > limit:
        out.append(f"… and {len(tests) - limit} more")
    return "\n".join(out)
