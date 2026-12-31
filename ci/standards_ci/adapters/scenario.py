"""Runs a scenario (scenario.py): each step is one test, in order, on machines standards makes when the first
step needs them. The first step that fails ends it, since the ones after it stand on it, and the report
has what the machines say of themselves."""

from __future__ import annotations

import shlex
import time

from .. import machines, release, scenario, shell
from ..providers import Failed
from . import Context, Outcome, Test

PAUSE = 5  # seconds between two looks of an `until`


def run(ctx: Context, only: list[str] | None = None, host: machines.Host | None = None) -> Outcome:
    # A step stands on the ones before it, so what failed runs again as the whole of it, on new machines.
    for m in list(getattr(host or ctx.host, "made", [])):
        m.remove()
    path = ctx.suite.machines
    plan = scenario.load(ctx.root, path)
    named = plan.systems(ctx.system or "ubuntu")
    host = host or ctx.host
    env = {"SYSTEMS": " ".join(dict.fromkeys(named.values())), "CI": "true"}
    up: dict[str, machines.Machine] = {}
    out = Outcome()
    ends = time.monotonic() + (ctx.limit or 7200)
    # What a person runs to see it again: all of it, since a step alone has nothing to stand on.
    again = f"standards run {ctx.suite.name} --on ci" + (f" --system {ctx.system}" if ctx.system else "")

    def machine(name: str) -> machines.Machine:
        nonlocal ends
        if name not in up:
            began = time.monotonic()
            m = host.machine(name, named[name])
            ctx.bench.step(f"the machine {name} ({named[name]})", m.make, tries=2, pause=10)
            up[name] = m
            for program in plan.install:
                m.put(release.program(ctx.root, program), f"/usr/local/bin/{program}", "0755")
            m.run("command -v restorecon >/dev/null 2>&1 && restorecon -R /usr/local/bin; true", limit=60)  # the label of its place
            for f in plan.files:
                m.put(f, f"/root/{f.name}")
            ends += time.monotonic() - began  # (getting a machine ready takes one minute or ten, and none of the steps')
        return up[name]

    for step in plan.steps:
        if step.only and named[step.on] not in step.only:
            continue
        m = machine(step.on)
        source = machine(step.source) if step.action == "copy" else None
        started, left = time.monotonic(), max(30, ends - time.monotonic())
        print(f"standards: {step.name}", flush=True)
        if step.action == "remove":
            m.remove()
            up.pop(step.on)
            continue
        if step.action == "reboot":
            ctx.bench.step(f"{step.on} again after a reboot", m.reboot, tries=1)
            done = shell.Done(0, "", time.monotonic() - started)
        elif step.action == "copy":
            done = machines.carry(source, m, step.what)
        elif step.action == "until":
            while True:
                done = m.run(step.what, limit=min(left, step.within), env=env)
                if done.ok or time.monotonic() - started > step.within:
                    break
                time.sleep(PAUSE)
        else:
            words = shlex.split(step.what)
            file = scenario.script(plan.file.parent, step.what)
            if file:
                m.put(file, f"/root/{file.name}")
                words[0] = f"/root/{file.name}"
            done = m.run(shlex.join(words) if file else step.what, limit=left, env=env)
        t = Test(id=step.name, name=step.name, seconds=time.monotonic() - started, command=again,
                 verdict="passed" if done.ok else "timed-out" if done.timed_out else "failed")
        out.tests.append(t)
        if ctx.live:
            ctx.live.test(t.name, t.verdict, t.seconds)
        if done.ok:
            continue
        file = scenario.script(plan.file.parent, step.what) if step.action == "run" else None
        t.file = ctx.rel(str(file or plan.file))
        t.output = shell.tail(done.output, 80, 8000)
        said = [x.strip() for x in shell.clean(done.output).splitlines() if x.strip() and not x.startswith("+")]
        t.message = f"it did not come true in {step.within} s" if step.action == "until" else f"ran out of time after {t.seconds:.0f} s" if done.timed_out else (said[-1][:300] if said else f"ended with {done.code}")
        try:
            (ctx.out / "services.log").write_text("\n".join(x.said() for x in up.values()))
        except (OSError, Failed) as e:
            print(f"standards: the machines could not be asked what is wrong: {e}", flush=True)
        break
    if only is not None:  # the answer is about the step that was asked for: a later one that failed counts as it
        bad = next((t for t in out.tests if t.verdict != "passed"), None)
        if bad:
            bad.id = only[0]
            out.tests = [bad]
    return out
