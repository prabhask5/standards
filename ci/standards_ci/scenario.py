"""A scenario: the steps of an end-to-end test on virtual machines, written as data (docs/ci-toml.md §
Scenarios). Read here, and refused with what is wrong; run by adapters/scenario.py."""

from __future__ import annotations

import shlex
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

TOP = {"install", "files", "step"}
STEP = {"on", "run", "copy", "from", "reboot", "remove", "until", "within", "only", "name"}
ACTIONS = ("run", "copy", "reboot", "remove", "until")
WITHIN = 180


class Wrong(Exception):
    """What is wrong with it, a line each."""


@dataclass
class Step:
    on: str
    action: str            # one of ACTIONS
    what: str = ""         # the command, or the path to copy
    source: str = ""       # copy: the machine it comes from
    within: int = WITHIN   # until: seconds
    only: list[str] = field(default_factory=list)  # the machine's systems it is for; all when empty
    name: str = ""


@dataclass
class Scenario:
    file: Path
    steps: list[Step]
    install: list[str] = field(default_factory=list)
    files: list[Path] = field(default_factory=list)

    @property
    def machines(self) -> list[str]:
        """Their names, in the order they come up in."""
        return list(dict.fromkeys(m for s in self.steps for m in (s.source, s.on) if m))

    def systems(self, text: str) -> dict[str, str]:
        """Which system each machine has: `ubuntu` for all, `ubuntu-to-fedora` in the machines' order."""
        named = text.split("-to-")
        return {m: named[min(i, len(named) - 1)] for i, m in enumerate(self.machines)}


def script(folder: Path, command: str) -> Path | None:
    """The file of the scenario's folder a step runs, or None for a command of the machine's."""
    words = shlex.split(command)
    at = folder / words[0] if words else folder
    return at if words and "/" not in words[0] and at.is_file() else None


def load(root: Path, path: str) -> Scenario:
    file = root / path
    problems: list[str] = []
    try:
        data = tomllib.loads(file.read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise Wrong(f"{path}: {e}") from None
    here = file.parent
    for key in set(data) - TOP:
        problems.append(f"{path}: {key}: unknown key (there are {', '.join(sorted(TOP))})")

    def texts(value, where: str) -> list[str]:
        value = [value] if isinstance(value, str) else value
        if isinstance(value, list) and all(isinstance(v, str) for v in value):
            return value
        problems.append(f"{path}: {where}: must be a string or a list of strings")
        return []

    files = []
    for pattern in texts(data.get("files", []), "files"):
        found = sorted(p for p in here.glob(pattern) if p.is_file())
        if not found:
            problems.append(f"{path}: files: nothing is named {pattern} beside it")
        files += found
    steps = []
    for n, s in enumerate(data.get("step", []), 1):
        where = f"step {n}"
        for key in set(s) - STEP:
            problems.append(f"{path}: {where}: {key}: unknown key (there are {', '.join(sorted(STEP))})")
        does = [a for a in ACTIONS if a in s]
        if len(does) != 1:
            problems.append(f"{path}: {where}: does exactly one of {', '.join(ACTIONS)}")
            continue
        if not isinstance(s.get("on"), str) or not s["on"].isidentifier():
            problems.append(f"{path}: {where}: `on` names the machine it happens on")
            continue
        action, value = does[0], s[does[0]]
        if action in ("reboot", "remove") and value is not True or action in ("run", "until", "copy") and not (isinstance(value, str) and value):
            problems.append(f"{path}: {where}: {action} is {'true' if action in ('reboot', 'remove') else 'a string'}")
            continue
        if action == "copy" and (not isinstance(s.get("from"), str) or s["from"] == s["on"] or not value.startswith("/")):
            problems.append(f"{path}: {where}: copies an absolute path `from` another machine")
            continue
        what = value if isinstance(value, str) else ""
        said = {"run": what, "copy": f"{what} from {s.get('from')}", "reboot": "reboots and comes back", "remove": "is gone", "until": f"until {what}"}[action]
        steps.append(Step(on=s["on"], action=action, what=what, source=s.get("from", ""), within=s.get("within", WITHIN),
                          only=texts(s.get("only", []), f"{where}: only"), name=s.get("name") or f"{s['on']}: {said}"))
    if not steps and not problems:
        problems.append(f"{path}: has no [[step]]")
    if problems:
        raise Wrong("\n".join(problems))
    return Scenario(file, steps, texts(data.get("install", []), "install"), files)
