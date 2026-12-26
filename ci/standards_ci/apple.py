"""What a Mac needs before it can build and try an iPhone app: the newest Xcode, an iPhone that is on, and a
finger (ARCHITECTURE.md § Machines for sessions). Every step is standards' own and is tried again."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .adapters import Context
from .providers import Bench, Failed, must

LABEL = "xcode-27"  # GitHub's Mac with this Xcode


def number(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text))


def xcode(ctx: Context, apps: Path = Path("/Applications")) -> str:
    """The newest Xcode that is out: what a beta builds, Apple does not take. Its folder, for DEVELOPER_DIR."""
    out = []
    for app in apps.glob("Xcode*.app"):
        if re.search(r"beta|candidate|_rc", str(app.resolve()), re.I) or re.search(r"beta|candidate|_rc", app.name, re.I):
            continue
        said = ctx.shell(["defaults", "read", str(app / "Contents/version"), "CFBundleShortVersionString"], limit=30)
        out.append((number(said.output if said.ok else app.name), str(app / "Contents/Developer")))
    if not out:
        raise Failed("there is no Xcode here")
    ctx.env["DEVELOPER_DIR"] = max(out)[1]
    return max(out)[1]


def newest(listed: dict) -> dict | None:
    """The iPhone to use of what `simctl list -j devices available` says: the newest Pro on the newest iOS."""
    best = None
    for runtime, devices in listed.get("devices", {}).items():
        if ".iOS-" not in runtime:
            continue
        for d in devices:
            m = re.fullmatch(r"iPhone (\d+)( Pro)?", d["name"])
            if m and (best is None or (number(runtime), int(m[1]), bool(m[2])) > best[0]):
                best = ((number(runtime), int(m[1]), bool(m[2])), {**d, "ios": ".".join(map(str, number(runtime)))})
    return best and best[1]


def simulator(ctx: Context) -> dict:
    """An iPhone that is on, and how it is called."""
    phone = newest(json.loads(must(ctx, ["xcrun", "simctl", "list", "-j", "devices", "available"], limit=300).output))
    if not phone:
        raise Failed("this Xcode has no iPhone to simulate")
    if phone.get("state") != "Booted":
        must(ctx, ["xcrun", "simctl", "bootstatus", phone["udid"], "-b"], limit=600)
    ctx.env["SIMULATOR_UDID"] = phone["udid"]
    return phone


def finger(ctx: Context) -> None:
    """AXe taps, swipes and types in the simulator, which Apple's own tools cannot."""
    if not ctx.shell("command -v axe", limit=20).ok:
        must(ctx, "brew install cameroncooke/axe/axe", limit=600, env={"HOMEBREW_NO_AUTO_UPDATE": "1", "HOMEBREW_NO_INSTALL_CLEANUP": "1", "HOMEBREW_NO_ENV_HINTS": "1"})
    must(ctx, "axe --version", limit=60)


def answers(ctx: Context) -> None:
    """An iPhone that has just been turned on for the first time shows its Home Screen minutes before it can be
    asked or touched."""
    must(ctx, ["axe", "describe-ui", "--udid", ctx.env["SIMULATOR_UDID"]], limit=90)


def prepare(ctx: Context, bench: Bench) -> None:
    bench.step("Xcode", lambda: xcode(ctx), tries=1)
    phone = bench.step("an iPhone", lambda: simulator(ctx))
    bench.step("AXe", lambda: finger(ctx))
    if phone:
        bench.step("the iPhone answers", lambda: answers(ctx), tries=8)


def path() -> str:
    return os.pathsep.join(p for p in ("/opt/homebrew/bin",) if os.path.isdir(p))

