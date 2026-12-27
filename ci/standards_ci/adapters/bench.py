"""Budgets of speed and size (ARCHITECTURE.md § Budgets). A shared runner is now fast and now slow, so a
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
LOST = 1.0       # … where the base is over its budget too: this machine cannot hold it, and its numbers jump
HEADROOM = 1.5   # where nothing can be compared: a size or a count this far over is no machine's fault
TIMED = re.compile(r"(^|[^a-z])(ns|us|µs|ms|s|rps|mbps|percent|permille|cpu|%)$|/s$", re.I)  # depends on the machine
MORE, MOST = 2, 5  # further measurements of what is over, each of both commits: so many, and more while it is not clear
UNCLEAR_S = 1200   # and not once it has taken this long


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


def poorer(b: dict, *values: float) -> float:
    return max(values) if "max" in b else min(values)


def worse(b: dict, head: float, base: float) -> bool:
    much = 1 + (LOST if over(b, base) else WORSE)
    return head > base * much if "max" in b else head < base / much


def clearly(b: dict, head: float, worst: float) -> bool:
    """The best of the change is not as good as the worst of the base: the two do not overlap."""
    return head != worst and poorer(b, head, worst) == head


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
    worst: dict[str, float] = {}  # of the base: what it can look like on this machine
    same = bool(late) and _same(ctx)
    if late and not same:
        place = _base(ctx)
        try:
            for n_round in range(1, MOST + 1):
                if place:
                    once = _again(ctx, command, place)
                    base = _best(limits, base, once)
                    for n in once.keys() & limits.keys():
                        worst[n] = poorer(limits[n], once[n], worst.get(n, once[n]))
                head = _best(limits, head, _again(ctx, command, ctx.dir))
                late = [n for n in late if over(limits[n], head[n])]
                suspect = [n for n in late if n not in base or worse(limits[n], head[n], base[n])]
                unclear = [n for n in suspect if n in base and not clearly(limits[n], head[n], worst[n])]
                if not suspect or n_round >= MORE and (not unclear or time.monotonic() - started > UNCLEAR_S):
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
            if same:
                t.message = f"{value}, over its budget, and the commit before has the same program: this change did not do it"
            elif name in base:
                if worse(b, head[name], base[name]) and clearly(b, head[name], worst[name]):
                    t.verdict, t.message = "failed", f"{value}, over its budget; the base commit has {base[name]:,g} on the same machine"
                elif over(b, base[name]):
                    t.message = f"{value}, over its budget, and so is the base commit with {base[name]:,g}: this machine cannot tell"
            elif TIMED.search(unit or name):
                t.message = f"{value}, over its budget, and nothing to compare it with on this machine"
            elif over(b, head[name], HEADROOM):
                t.verdict, t.message = "failed", f"{value}, over its budget"
        out.tests.append(t)
    return out


def _again(ctx: Context, command: str, where: Path) -> dict[str, float]:
    done = ctx.shell(command, cwd=where)
    return {n: v for n, (v, _) in measured(done.output).items()} if done.ok else {}


def _best(limits: dict[str, dict], a: dict[str, float], b: dict[str, float]) -> dict[str, float]:
    return {n: better(limits[n], *(x[n] for x in (a, b) if n in x)) for n in {**a, **b} if n in limits}


def _start(ctx: Context) -> str | None:
    """The commit the change starts from, outside a pull request the one before, and it is there to be read."""
    sha = ctx.base or _parent(ctx)
    if sha and not changes.git(ctx.root, "cat-file", "-t", sha):
        changes.git(ctx.root, "fetch", "--quiet", "--depth", "1", "origin", sha)
    return sha


def _same(ctx: Context) -> bool:
    """Whether nothing but workflows differs from that commit: when standards tries a new version of itself, only
    the version called does. Measuring one program against itself tells nothing, and takes four times as long."""
    sha = _start(ctx)
    trees = [changes.git(ctx.root, "ls-tree", "-r", c) for c in (sha, "HEAD")] if sha else []
    there = [[x for x in t.splitlines() if not x.partition("\t")[2].startswith(".github/")] for t in trees]
    return bool(there and there[0]) and there[0] == there[1]


def _base(ctx: Context) -> Path | None:
    """The project at the commit the change starts from, in a checkout beside this one."""
    sha = _start(ctx)
    if not sha:
        return None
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
    # What measures is this commit's, also where the base has no such program yet: one ruler for both.
    for word in re.findall(r"[\w./-]+", ctx.suite.run or ""):
        if "/" in word and (ctx.dir / word).is_file() and not (place / word).exists():
            (place / word).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ctx.dir / word, place / word)
    return place


def _parent(ctx: Context) -> str | None:
    """The commit before this one: it is written in the commit itself, also in a checkout without history."""
    m = re.search(r"^parent (\w+)$", changes.git(ctx.root, "cat-file", "-p", "HEAD"), re.M)
    return m[1] if m else None


def _root(place: Path, ctx: Context) -> Path:
    for _ in ctx.dir.relative_to(ctx.root).parts:
        place = place.parent
    return place
