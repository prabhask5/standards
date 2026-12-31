"""What a change touches: its files, its lines, and the tests that can be affected by it."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")


def git(root: Path, *args: str) -> str:
    # (a name with a letter outside ASCII comes in quotes and in numbers else)
    got = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=root, capture_output=True, text=True, errors="replace")
    return got.stdout if got.returncode == 0 else ""


def base(root: Path) -> str | None:
    """The commit a branch left main at."""
    if os.environ.get("STANDARDS_BASE"):
        return os.environ["STANDARDS_BASE"]
    for ref in ("origin/HEAD", "origin/main", "origin/master"):
        got = git(root, "merge-base", "HEAD", ref).strip()
        if got:
            return got
    return None


def files(root: Path, since: str | None) -> list[str] | None:
    """The files changed since a commit, what is not committed yet included; None when unknown."""
    if not since:
        return None
    out = set(git(root, "diff", "--name-only", since).split("\n")) | set(git(root, "ls-files", "--others", "--exclude-standard").split("\n"))
    return sorted(out - {""})


def lines(root: Path, since: str) -> dict[str, set[int]]:
    """The lines a change added or altered, by file."""
    out: dict[str, set[int]] = {}
    file = None
    for line in git(root, "diff", "-U0", "--no-color", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/", since).split("\n"):
        if line.startswith("+++ "):
            file = line[6:].rstrip("\t") if line.startswith("+++ b/") else None
        m = HUNK.match(line)
        if m and file:
            start, n = int(m.group(1)), int(m.group(2) or 1)
            out.setdefault(file, set()).update(range(start, start + n))
    for name in git(root, "ls-files", "--others", "--exclude-standard").split("\n"):  # not committed yet: all of it is new
        if name:
            try:
                out[name] = set(range(1, len((root / name).read_text().splitlines()) + 1))
            except (OSError, UnicodeDecodeError):
                continue
    return out


IMPORT = re.compile(r"""(?:from|import|require\()\s*\(?["'](\.{1,2}/[^"']+)["']""")


def importers(root: Path, folder: Path, tests: list[str], changed: list[str]) -> list[str]:
    """The JavaScript test files that reach a changed file through their imports, or changed
    themselves. Anything changed that no import reaches (data, configuration) keeps them all."""
    want = {str((root / c).resolve()) for c in changed}
    memo: dict[str, set[str]] = {}

    def reach(path: str, trail: frozenset = frozenset()) -> set[str]:
        if path in memo or path in trail:
            return memo.get(path, set())
        out = {path}
        try:
            text = Path(path).read_text(errors="replace")
        except OSError:
            return set()
        for target in IMPORT.findall(text):
            to = os.path.normpath(os.path.join(os.path.dirname(path), target))
            for option in (to, *(to + e for e in (".ts", ".tsx", ".js", ".mjs", "/index.ts", "/index.js"))):
                if os.path.isfile(option):
                    out |= reach(option, trail | {path})
                    break
        memo[path] = out
        return out

    reached = {t: reach(str((folder / t).resolve())) for t in tests}
    known = set().union(*reached.values()) if reached else set()
    if any(w not in known for w in want if w.startswith(str(folder.resolve())) and not w.endswith(".md")):
        return tests
    return [t for t in tests if reached[t] & want]
