"""`standards run SUITE --on ci`: one suite on GitHub's machines, from what is in the checkout now
(ARCHITECTURE.md § One suite). For what a computer cannot run: virtual machines, a browser it lacks, a
system it is not."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from . import github, wait

BRANCH = "standards/run-"  # a branch of ours: made for the run, and gone after it
APPEAR = 120


class Refused(Exception):
    """It cannot be run there; the text says why and what to do."""


def _git(root: Path, *args: str, env: dict | None = None) -> str:
    done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, env={**os.environ, **(env or {})})
    if done.returncode:
        raise Refused(f"git {args[0]}: {done.stderr.strip() or done.stdout.strip()}")
    return done.stdout.strip()


def snapshot(root: Path) -> str:
    """A commit of the checkout as it is, uncommitted and new files with it, on top of HEAD. The branch,
    the index and the files are left as they are."""
    with tempfile.TemporaryDirectory() as d:
        env = {"GIT_INDEX_FILE": str(Path(d) / "index")}
        _git(root, "read-tree", "HEAD", env=env)
        _git(root, "add", "--all", env=env)
        tree = _git(root, "write-tree", env=env)
    who = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "standards"), ("EMAIL", "standards@example.com"))}
    return _git(root, "commit-tree", tree, "-p", "HEAD", "-m", "What is in the checkout, for one suite", env=who)


def run(root: Path, suite: str, tests: list[str], system: str | None, out=print) -> int:
    """Send it there, say its failures as they come, and take the branch away again."""
    repo = github.here(root)
    commit = snapshot(root)
    branch = f"{BRANCH}{uuid.uuid4().hex[:10]}"
    _git(root, "push", "--quiet", "--no-verify", "origin", f"{commit}:refs/heads/{branch}")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # so that the branch goes also then
    try:
        try:
            github.call("POST", f"repos/{repo}/actions/workflows/ci.yml/dispatches",
                        {"ref": branch, "inputs": {"suite": suite + (f"@{system}" if system else ""), "tests": "\n".join(tests)}})
        except github.Error as e:
            if e.status == 422:
                raise Refused("this repository's .github/workflows/ci.yml cannot run one suite yet: take the standard's newest one from main") from None
            raise
        started = time.monotonic()
        while not wait.runs(repo, commit):
            if time.monotonic() - started > APPEAR:
                raise Refused("GitHub did not start the run")
            time.sleep(5)
        return wait.follow(root, commit, out)
    finally:
        try:
            github.call("DELETE", f"repos/{repo}/git/refs/heads/{branch}")
        except github.Error as e:
            out(f"The branch {branch} is still there ({e}); the reconciler removes it tomorrow.")
