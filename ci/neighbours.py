#!/usr/bin/env python3
"""Tries this version of the pipeline on the repositories that use it, before the tag they call moves.

    neighbours.py <folder of the version they call now> [repository…]

Each public repository of the owner whose ci.yml calls the pipeline is cloned, planned and given the
checks every repository gets, by the version it calls now and by this one. What passes with the old
and fails with the new is this version's fault, whatever the reason, and the tag stays where it is.
Reading them needs no permission, and nothing of theirs is run."""

from __future__ import annotations

import base64
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from standards_ci import github  # noqa: E402

TRIED = {"the plan": ["plan", "--mode", "main"], "hygiene": ["run", "hygiene", "--install"], "sync": ["run", "sync"]}


def users(here: str) -> list[str]:
    """The public repositories whose CI is this repository's pipeline."""
    found = []
    for repo in github.every(f"users/{here.split('/')[0]}/repos"):
        if repo["private"] or repo["archived"] or repo["full_name"] == here:
            continue
        try:
            text = base64.b64decode(github.get(f"repos/{repo['full_name']}/contents/.github/workflows/ci.yml")["content"]).decode()
        except github.Error:
            continue
        if f"{here}/.github/workflows/standards.yml" in text:
            found.append(repo["full_name"])
    return found


def attempt(version: Path, root: Path, args: list[str]) -> tuple[bool, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("STANDARDS_") and k not in ("GITHUB_OUTPUT", "GH_TOKEN", "GITHUB_TOKEN")}
    done = subprocess.run([sys.executable, str(version / "ci/standards.py"), *args],
                          cwd=root, env=env, capture_output=True, text=True, timeout=600)
    return done.returncode == 0, (done.stdout + done.stderr).strip()


def compare(old: Path, new: Path, name: str, url: str) -> list[str]:
    """What this version breaks in one repository."""
    broken = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        if subprocess.run(["git", "clone", "-q", "--depth", "1", url, str(root)], capture_output=True).returncode:
            return []  # GitHub did not answer: says nothing about this version
        for what, args in TRIED.items():
            ok, said = attempt(new, root, args)
            if not ok and (not (old / "ci/standards.py").is_file() or attempt(old, root, args)[0]):
                broken.append(f"{name}: {what} passes with the version it calls now and fails with this one\n    " + "\n    ".join(said.splitlines()[-15:]))
    return broken


def main() -> int:
    old, new = Path(sys.argv[1]).resolve(), Path(__file__).resolve().parents[1]
    names = sys.argv[2:] or users(os.environ["GITHUB_REPOSITORY"])
    with ThreadPoolExecutor(4) as pool:
        broken = [b for found in pool.map(lambda n: compare(old, new, n, f"https://github.com/{n}"), names) for b in found]
    print("\n".join(broken) or f"This version changes nothing for the worse in {', '.join(names) or 'no repository'}.")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
