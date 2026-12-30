"""One adapter for each test runner (ARCHITECTURE.md § Adapters): run its tests, or some of them, and say
what became of each one, from the runner's own report and never from its log.

An adapter is a function `run(ctx, only) -> Outcome`. `only` is the tests to run (`Test.id` of an
earlier outcome), or None for all of them. What is wrong with the repository's code before any test
could run (it does not compile) is `Outcome.broken`: the repository's, like a failed test.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .. import coverage, shell


@dataclass
class Test:
    id: str                 # what the adapter selects it by
    name: str               # what a person calls it
    seconds: float = 0.0
    verdict: str = "passed"  # passed | failed | skipped | timed-out
    file: str | None = None
    line: int | None = None
    message: str | None = None
    output: str | None = None
    command: str | None = None  # what runs it alone


class Outside(Exception):
    """What a suite needs from outside did not come, on this commit and on the one it starts from: nobody's
    change did it. (what was asked for, the output)"""


@dataclass
class Outcome:
    tests: list[Test] = field(default_factory=list)
    broken: str | None = None        # the repository's code does not build: the end of the output
    broken_command: str | None = None


@dataclass
class Context:
    root: Path               # the repository
    dir: Path                # the project the suite belongs to, inside it
    out: Path                # where reports and logs go, outside the checkout
    suite: object            # config.Suite
    env: dict[str, str] = field(default_factory=dict)
    limit: float | None = None   # seconds for the whole run
    shard: tuple[int, int] = (1, 1)
    pick: object = None          # (list of ids, the tests in each) -> the ids of this shard
    related: list[str] | None = None  # only the tests a change to these files can affect; None for all

    changed: dict | None = None  # the lines a change added, by file, when what runs them is to be measured
    files: list[str] | None = None    # every file the change touched
    base: str | None = None      # the commit the change starts from
    lines: coverage.Lines = field(default_factory=coverage.Lines)
    container: str | None = None  # the image every command of the suite runs in
    system: str | None = None     # which of the suite's systems this job is for
    bench: object = None          # providers.Bench: where an adapter's own steps are recorded
    live: object = None           # live.Live, for a run the dashboard follows
    host: object = None           # machines.Host, for a scenario
    late: bool = False            # a command of this suite was ended because its time was over
    whole: bool = False           # a nightly run or a release: what is bounded by time gets more of it

    def measures(self, *endings: str) -> bool:
        """Whether the change has code of this suite's language whose running is worth measuring."""
        return any(f.endswith(endings) and coverage.counts(f) for f in self.changed or {})

    @property
    def log(self) -> Path:
        return self.out / "output.log"

    def shell(self, command, **kw) -> shell.Done:
        kw.setdefault("limit", self.limit)
        if self.live:
            kw.setdefault("heard", self.live.line)
        cwd, env = kw.pop("cwd", self.dir), {**self.env, **kw.pop("env", {})}
        if not self.container:
            done = shell.run(command, cwd=cwd, env=env, log=self.log, **kw)
            self.late = self.late or done.timed_out
            return done
        # The checkout at its own path, as the user that owns it, so that what is made there and what is
        # said about it are the same inside and outside.
        name = f"standards-{uuid.uuid4().hex[:12]}"
        inside = ["bash", "-o", "pipefail", "-c", command] if isinstance(command, str) else [str(c) for c in command]
        places = dict.fromkeys(str(p) for p in (self.root, self.out, *([cwd] if not Path(cwd).is_relative_to(self.root) and not Path(cwd).is_relative_to(self.out) else [])))
        done = shell.run(["docker", "run", "--rm", "--init", "--name", name, "--user", f"{os.getuid()}:{os.getgid()}", "-w", str(cwd), *[x for p in places for x in ("-v", f"{p}:{p}")],
                          "-e", "HOME=/tmp", *[x for k, v in env.items() if k != "PATH" for x in ("-e", f"{k}={v}")], self.container, *inside],
                         cwd=self.root, env=self.env, log=self.log, **kw)
        if done.timed_out:  # only the client was ended
            self.late = True
            shell.run(["docker", "rm", "-f", name], cwd=self.root, limit=60)
        return done

    def rel(self, path: str | None) -> str | None:
        """A path as the repository names it."""
        if not path:
            return None
        p = Path(path.removeprefix("file://"))
        p = p if p.is_absolute() else self.dir / p
        try:
            return str(p.resolve().relative_to(self.root.resolve()))
        except ValueError:
            return str(path)

    def where(self) -> str:
        """`cd <project> && ` for a command given to a person, empty at the repository's root."""
        rel = os.path.relpath(self.dir, self.root)
        return "" if rel == "." else f"cd {rel} && "


def get(name: str):
    """The adapter of a runner, or None. Imported here so that a missing one is a plain answer."""
    from . import bench, checks, cmake, gotest, image, iphone, javascript, nextest, python, scenario
    return {
        "nextest": nextest.run, "go": gotest.run,
        "vitest": javascript.vitest, "jest": javascript.jest, "node-test": javascript.node_test,
        "playwright": javascript.playwright,
        "pytest": python.pytest, "unittest": python.unittest,
        "ctest": cmake.ctest, "fuzz": cmake.fuzz, "go-fuzz": gotest.fuzz,
        "image": image.run, "bench": bench.run, "scenario": scenario.run,
        **{c: checks.run for c in checks.SUITES}, **iphone.SUITES,
    }.get(name)
