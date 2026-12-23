"""Keeps build output small (ARCHITECTURE.md § Small builds). Every checkout has its own, and the tools that make
it never remove any: what an older version left, and the output of a checkout nobody builds any more.

Only what a build makes again is removed, and only where the build tool's own mark says that it is its
output: Cargo's `CACHEDIR.TAG` in a `target/`, CMake's `CMakeCache.txt` in an ignored folder.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

DAY = 86400.0
OLD_DAYS = 3        # a build product this much older than its newest namesake is an older version's
IDLE_DAYS = 14      # output nobody built for this long goes whole
HASHED = re.compile(r"^(.+)-([0-9a-z]{13,}|[0-9a-f]{16})(\..*)?$")
SKIP = {"node_modules", ".git", ".venv", "venv", ".pnpm-store"}


def size(path: Path) -> int:
    """Bytes on the disk, a file with several names counted once."""
    seen, total, todo = set(), 0, [path]
    while todo:
        p = todo.pop()
        try:
            s = p.lstat()
            if (s.st_dev, s.st_ino) in seen:
                continue
            seen.add((s.st_dev, s.st_ino))
            total += s.st_blocks * 512
            if p.is_dir() and not p.is_symlink():
                todo += list(p.iterdir())
        except OSError:
            continue
    return total


def outputs(root: Path, depth: int = 5) -> list[Path]:
    """The build folders below a folder."""
    found, todo = [], [(root, 0)]
    while todo:
        folder, level = todo.pop()
        try:
            entries = [e for e in os.scandir(folder) if e.is_dir(follow_symlinks=False)]
        except OSError:
            continue
        for e in entries:
            p = Path(e.path)
            if e.name == "target" and (p / "CACHEDIR.TAG").is_file():
                found.append(p)
            elif (p / "CMakeCache.txt").is_file() and _ignored(p):
                found.append(p)
            elif e.name not in SKIP and level < depth:
                todo.append((p, level + 1))
    return sorted(found)


def _ignored(p: Path) -> bool:
    return subprocess.run(["git", "check-ignore", "-q", p.name], cwd=p.parent, capture_output=True).returncode == 0


def last_built(output: Path) -> float:
    """When something was last built there."""
    places = [output, *output.glob("*/.fingerprint"), *output.glob("*/deps"), *output.glob("*/*/.fingerprint"), *output.glob("*/incremental"), *output.glob(".ninja_log")]
    return max(p.stat().st_mtime for p in places if p.exists())


def leftovers(target: Path) -> list[Path]:
    """In a Cargo `target/`: what an older version of a crate, of a dependency or of the compiler left
    beside its successor. Two versions both in use are built together, so neither is much older."""
    out: list[Path] = []
    for deps in [*target.glob("*/deps"), *target.glob("*/*/deps")]:
        for folder, by_file in ((deps, True), (deps.parent / "incremental", False), (deps.parent / ".fingerprint", False), (deps.parent / "build", False)):
            groups: dict[str, dict[str, list[Path]]] = {}
            try:
                entries = list(folder.iterdir())
            except OSError:
                continue
            for p in entries:
                m = HASHED.match(p.name)
                if m:
                    name = m.group(1).removeprefix("lib") if by_file else m.group(1)
                    groups.setdefault(name, {}).setdefault(m.group(2), []).append(p)
            for versions in groups.values():
                when = {h: max(_mtime(p) for p in files) for h, files in versions.items()}
                newest = max(when.values())
                out += [p for h, files in versions.items() if newest - when[h] > OLD_DAYS * DAY for p in files]
    return out


def _mtime(p: Path) -> float:
    try:
        return p.lstat().st_mtime
    except OSError:
        return 0.0


def _remove(p: Path) -> None:
    shutil.rmtree(p, ignore_errors=True) if p.is_dir() and not p.is_symlink() else p.unlink(missing_ok=True)


def tidy(root: Path, idle: bool = True, dry: bool = False, now: float | None = None) -> list[tuple[Path, str, int]]:
    """What was removed (or would be): the folder, why, and its bytes. A folder something was built in
    during the last hour is left alone: a build may be at work there."""
    now, done = now or time.time(), []
    for output in outputs(root):
        built = last_built(output)
        if now - built < 3600 and idle:
            continue
        if idle and now - built > IDLE_DAYS * DAY:
            done.append((output, f"nothing built there for {int((now - built) // DAY)} days", size(output)))
            if not dry:
                _remove(output)
            continue
        old = leftovers(output) if (output / "CACHEDIR.TAG").is_file() else []
        freed = sum(size(p) for p in old)
        if old:
            done.append((output, "left by older versions", freed))
            if not dry:
                for p in old:
                    _remove(p)
    return done


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB", "MB") else f"{n:.1f} {unit}"
        n /= 1000
    return ""
