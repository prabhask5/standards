"""Which lines of a change no test runs. Not a percentage and not a gate: a list an agent or a reviewer
reads, because a new line that nothing runs is a line nothing would notice breaking.

Each adapter that can measure leaves what its runner says in `Context.lines`: for each file, the lines
that ran and the ones that could have. Only the lines a change added are kept.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

CODE = re.compile(r"\.(go|py|[cm]?[jt]sx?|rs|svelte)$")
TESTS = re.compile(r"(^|/)(tests?|__tests__|fixtures|testdata|e2e|bench(es)?|examples)/|_test\.go$|\.(test|spec)\.[cm]?[jt]sx?$|(^|/)(test_[^/]*|conftest)\.py$|\.config\.[cm]?[jt]s$|\.d\.ts$")


class Lines:
    """What ran (`hit`) and what could have (`all`), by file as the repository names it."""

    def __init__(self) -> None:
        self.hit: dict[str, set[int]] = {}
        self.all: dict[str, set[int]] = {}

    def add(self, file: str, hit, every) -> None:
        self.hit.setdefault(file, set()).update(hit)
        self.all.setdefault(file, set()).update(every)

    def of(self, changed: dict[str, set[int]]) -> dict[str, dict[str, list[int]]]:
        """For the job's record: of the changed lines, the ones that ran and the ones that did not."""
        out = {}
        for file, lines in changed.items():
            if file in self.all and counts(file):
                could = lines & self.all[file]
                if could:
                    out[file] = {"ran": sorted(could & self.hit.get(file, set())), "not": sorted(could - self.hit.get(file, set()))}
        return out


def counts(file: str) -> bool:
    """Code a test could run: not a test, a fixture or a configuration file."""
    return bool(CODE.search(file)) and not TESTS.search(file)


def merge(parts: list[dict]) -> dict[str, dict[str, list[int]]]:
    """The jobs' findings as one: a line that ran in any of them ran."""
    ran, missed = {}, {}
    for part in parts:
        for file, x in part.items():
            ran.setdefault(file, set()).update(x["ran"])
            missed.setdefault(file, set()).update(x["not"])
    return {f: {"ran": sorted(ran[f]), "not": sorted(missed[f] - ran[f])} for f in sorted(ran)}


def spans(lines: list[int]) -> str:
    """12-15, 20"""
    out: list[list[int]] = []
    for n in lines:
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(f"{a}-{b}" if a != b else str(a) for a, b in out)


def say(found: dict[str, dict[str, list[int]]]) -> str:
    """For the comment and the terminal; empty when nothing was measured."""
    total = sum(len(x["ran"]) + len(x["not"]) for x in found.values())
    missed = sum(len(x["not"]) for x in found.values())
    if not total:
        return ""
    if not missed:
        return f"Every line this change adds is run by a test ({total})."
    rows = sorted(((len(x["not"]), f) for f, x in found.items() if x["not"]), key=lambda r: (-r[0], r[1]))
    head = f"**{missed} of the {total} lines this change adds are run by no test:**"
    body = [f"- `{f}`: {spans(found[f]['not'])}" for _, f in rows[:15]]
    return "\n".join([head, "", *body, *([f"- …and {len(rows) - 15} more files"] if len(rows) > 15 else [])])


# ---- what each runner reports ------------------------------------------------------------------------


def go(ctx, profile: Path, module: str) -> None:
    """`go test -coverprofile`: <module>/<file>:<line>.<col>,<line>.<col> <statements> <count>"""
    try:
        text = profile.read_text()
    except OSError:
        return
    hit: dict[str, set[int]] = {}
    every: dict[str, set[int]] = {}
    for m in re.finditer(r"^(\S+):(\d+)\.\d+,(\d+)\.(\d+) \d+ (\d+)$", text, re.M):
        file = ctx.rel(m.group(1).removeprefix(module + "/"))
        # A block that ends in column 2 or less ends on its closing brace, which is no statement.
        lines = range(int(m.group(2)), int(m.group(3)) + (0 if int(m.group(4)) <= 2 and m.group(3) != m.group(2) else 1))
        every.setdefault(file, set()).update(lines)
        if int(m.group(5)):
            hit.setdefault(file, set()).update(lines)
    for file, lines in every.items():
        ctx.lines.add(file, hit.get(file, ()), lines)


def lcov(ctx, report: Path) -> None:
    """lcov, as node's test runner and most others write it."""
    try:
        text = report.read_text()
    except OSError:
        return
    for part in text.split("end_of_record"):
        name = re.search(r"^SF:(.+)$", part, re.M)
        if not name:
            continue
        got = {int(a): int(b) for a, b in re.findall(r"^DA:(\d+),(\d+)", part, re.M)}
        file = ctx.rel(name.group(1))
        blank = set()
        try:  # node counts every line; an empty one, a brace or a comment is nothing a test runs
            for n, line in enumerate((ctx.root / file).read_text(errors="replace").splitlines(), 1):
                if not re.search(r"\w", re.sub(r"^\s*(//|/?\*).*", "", line)):
                    blank.add(n)
        except OSError:
            continue
        ctx.lines.add(file, {n for n, c in got.items() if c} - blank, set(got) - blank)


def istanbul(ctx, report: Path) -> None:
    """Istanbul's JSON, as Vitest's coverage writes it: statements with where each starts."""
    try:
        data = json.loads(report.read_text())
    except (OSError, ValueError):
        return
    for path, f in data.items():
        starts = {k: v["start"]["line"] for k, v in f.get("statementMap", {}).items()}
        ctx.lines.add(ctx.rel(path), {starts[k] for k, n in f.get("s", {}).items() if n and k in starts}, set(starts.values()))


def python_env(ctx) -> dict[str, str]:
    here = Path(__file__).resolve().parent / "pycover"
    folder = ctx.out / "cover"
    folder.mkdir(exist_ok=True)
    before = ctx.env.get("PYTHONPATH") or __import__("os").environ.get("PYTHONPATH", "")
    return {"PYTHONPATH": f"{here}:{before}" if before else str(here), "STANDARDS_COVER": str(folder), "STANDARDS_COVER_ROOT": str(ctx.root)}


def python(ctx) -> None:
    hit: dict[str, set[int]] = {}
    for p in (ctx.out / "cover").glob("py-*.json"):
        try:
            for file, lines in json.loads(p.read_text()).items():
                hit.setdefault(file, set()).update(lines)
        except (OSError, ValueError):
            continue
    if not hit:
        return
    for file in ctx.changed or {}:
        if file.endswith(".py") and (ctx.root / file).is_file():
            ctx.lines.add(file, hit.get(file, ()), _statements(ctx.root / file))


def _statements(path: Path) -> set[int]:
    """The lines Python has code for, without docstrings and the `def` line's own annotations."""
    try:
        code = compile(path.read_text(), str(path), "exec")
    except (OSError, SyntaxError, ValueError):
        return set()
    out, todo = set(), [code]
    while todo:
        c = todo.pop()
        out |= {n for _, _, n in c.co_lines() if n}
        todo += [x for x in c.co_consts if hasattr(x, "co_lines")]
    return out
