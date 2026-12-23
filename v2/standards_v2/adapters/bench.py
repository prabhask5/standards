"""Budgets of speed and size (docs/v2/spec.md § 8.4). A shared runner is now fast and now slow, so a
number over its budget is only a failure when the commit the change starts from, measured on the same
machine, does better.

The suite's `run` prints a line for each thing it measured, `<name> <value> [unit]`; `budgets` is a TOML
file of what each may be: `[[budget]]` with `name` and `max` or `min`, or `<name> = <max>`.
"""

from __future__ import annotations

import re
import shutil
import tempfile
import time
import tomllib
from pathlib import Path

from .. import changes, shell
from . import Context, Outcome, Test

LINE = re.compile(r"^\s*([A-Za-z][\w.\-/]*)\s*[:=]?\s+(-?[\d,_]+(?:\.\d+)?)(?:\s+(\S+))?\s*$", re.M)
WORSE = 0.10     # how much worse than the base is worse, and not the weather
HEADROOM = 1.5   # where there is no base to compare with (main, a release), on a machine we do not know
MORE = 2         # further measurements of what is over, each of both commits, the best of all counts


def budgets(path: Path) -> dict[str, dict]:
    data = tomllib.loads(path.read_text())
    out = {b["name"]: b for b in data.pop("budget", [])}
    for key, value in data.items():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            out[key] = {"name": key, "max": value}
    return out


def measured(text: str) -> dict[str, tuple[float, str]]:
    return {m.group(1): (float(re.sub(r"[,_]", "", m.group(2))), m.group(3) or "") for m in LINE.finditer(shell.clean(text))}


def over(b: dict, value: float, room: float = 1.0) -> bool:
    return value > b["max"] * room if "max" in b else value < b["min"] / room


def better(b: dict, *values: float) -> float:
    return min(values) if "max" in b else max(values)


def worse(b: dict, head: float, base: float) -> bool:
    return head > base * (1 + WORSE) if "max" in b else head < base * (1 - WORSE)


def run(ctx: Context, only: list[str] | None = None) -> Outcome:
    started, command, file = time.monotonic(), ctx.suite.run, ctx.suite.budgets
    limits = budgets(ctx.root / file)
    done = ctx.shell(command)
    if not done.ok:
        return Outcome(broken=shell.tail(done.output, 80, 8000), broken_command=ctx.where() + command)
    got = measured(done.output)
    head = {n: v for n, (v, _) in got.items()}
    late = [n for n, b in limits.items() if n in head and over(b, head[n])]
    base: dict[str, float] = {}
    if late:
        place = _base(ctx)
        try:
            for _ in range(MORE):
                if place:
                    base = _best(limits, base, _again(ctx, command, place))
                head = _best(limits, head, _again(ctx, command, ctx.dir))
                late = [n for n in late if over(limits[n], head[n])]
                if not late:
                    break
        finally:
            if place:
                changes.git(ctx.root, "worktree", "remove", "--force", str(_root(place, ctx)))
    out = Outcome()
    seconds = (time.monotonic() - started) / max(1, len(limits))
    for name, b in limits.items():
        unit = got.get(name, (0, ""))[1] or b.get("unit", "")
        limit = f"{'at most' if 'max' in b else 'at least'} {b.get('max', b.get('min')):,}{' ' + unit if unit else ''}"
        t = Test(id=name, name=f"{name}: {limit}", seconds=seconds, file=file, command=ctx.where() + command)
        if name not in head:
            t.verdict, t.message = "failed", f"`{command}` measured nothing named {name}"
        elif name in late:
            value = f"{head[name]:,g}{' ' + unit if unit else ''}"
            if name in base:
                if worse(b, head[name], base[name]):
                    t.verdict, t.message = "failed", f"{value}, over its budget; the base commit has {base[name]:,g} on the same machine"
            elif over(b, head[name], HEADROOM):
                t.verdict, t.message = "failed", f"{value}, over its budget by more than another machine explains"
        out.tests.append(t)
    return out


def _again(ctx: Context, command: str, where: Path) -> dict[str, float]:
    done = ctx.shell(command, cwd=where)
    return {n: v for n, (v, _) in measured(done.output).items()} if done.ok else {}


def _best(limits: dict[str, dict], a: dict[str, float], b: dict[str, float]) -> dict[str, float]:
    return {n: better(limits[n], *(x[n] for x in (a, b) if n in x)) for n in {**a, **b} if n in limits}


def _base(ctx: Context) -> Path | None:
    """The project at the commit the change starts from, in a checkout beside this one."""
    sha = ctx.base
    if not sha:
        return None
    if not changes.git(ctx.root, "cat-file", "-t", sha):
        changes.git(ctx.root, "fetch", "--quiet", "--depth", "1", "origin", sha)
    there = Path(tempfile.mkdtemp(prefix="standards-base-", dir=ctx.out)) / "base"
    changes.git(ctx.root, "worktree", "add", "--detach", "--force", str(there), sha)
    place = there / ctx.dir.relative_to(ctx.root)
    if not place.is_dir():
        shutil.rmtree(there, ignore_errors=True)
        return None
    # What is installed or fetched is the same for both: linked, not made again.
    for name in ("node_modules",):
        if (ctx.dir / name).is_dir() and not (place / name).exists():
            (place / name).symlink_to(ctx.dir / name)
    return place


def _root(place: Path, ctx: Context) -> Path:
    for _ in ctx.dir.relative_to(ctx.root).parts:
        place = place.parent
    return place
