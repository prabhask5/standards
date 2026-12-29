"""The dashboard, for whoever reaches only GitHub (docs/machines.md, Where the dashboard cannot be reached): a question
is a commit on a branch of its own in a private repository of the owner's, `standards-line`. GitHub tells the dashboard,
which answers with a commit on another branch. It is slower, two or three seconds each way, and says nothing that would
not be said over the network."""

from __future__ import annotations

import json
import re
import secrets
import subprocess
import tempfile
import time
from pathlib import Path

NAME = "standards-line"
LARGEST = 20_000_000
PAUSE = 1.0


class Away(Exception):
    """This way is not open either."""


class Post:
    def __init__(self, repo: str, url: str = ""):
        self.repo, self.url, self.id, self.n, self.had = repo, url or f"https://github.com/{repo}.git", secrets.token_hex(8), 0, ""
        self.folder = tempfile.TemporaryDirectory(prefix="standards-line-")
        self.git("init", "-q")
        try:
            self.git("ls-remote", self.url, "refs/heads/none")
        except subprocess.CalledProcessError as e:
            raise Away(e.stderr.decode(errors="replace").strip()[-200:]) from None

    def git(self, *args: str, given: bytes | None = None) -> bytes:
        who = ["-c", "user.name=standards", "-c", "user.email=standards@localhost", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"]
        return subprocess.run(["git", *who, *args], cwd=self.folder.name, input=given, capture_output=True, check=True, timeout=300).stdout

    def commit(self, files: dict[str, bytes]) -> str:
        lines = [f"100644 blob {self.git('hash-object', '-w', '--stdin', given=content).decode().strip()}\t{name}\n" for name, content in files.items()]
        tree = self.git("mktree", given="".join(lines).encode()).decode().strip()
        return self.git("commit-tree", tree, "-m", "a question").decode().strip()

    def call(self, method: str, path: str, secret: str = "", body: bytes | None = None, timeout: float = 60) -> tuple[int, bytes]:
        """What the dashboard answered: its status and the body."""
        if body is not None and len(body) > LARGEST:
            raise Away(f"over GitHub at most {LARGEST // 1_000_000} MB go at once")
        self.n += 1
        ask = {"n": self.n, "method": method, "path": path, "secret": secret}
        try:
            commit = self.commit({"ask.json": json.dumps(ask).encode(), **({"body": body} if body is not None else {})})
            self.git("push", "-q", "--no-verify", "-f", self.url, f"{commit}:refs/heads/asks/{self.id}")
            until = time.monotonic() + timeout + 60
            while time.monotonic() < until:
                now = self.git("ls-remote", self.url, f"refs/heads/answers/{self.id}").decode().split("\t")[0]
                if now and now != self.had:
                    self.git("fetch", "-q", "--depth=1", self.url, now)
                    self.had = now
                    said = json.loads(self.git("show", f"{now}:answer.json"))
                    if said["n"] == self.n:
                        return said["status"], self.git("show", f"{now}:body")
                time.sleep(PAUSE)
        except subprocess.CalledProcessError as e:
            raise Away(e.stderr.decode(errors="replace").strip()[-300:]) from None
        except subprocess.TimeoutExpired:
            raise Away("GitHub did not answer in time") from None
        raise Away(f"the dashboard did not answer over {self.repo}: is that repository private, and its GitHub App installed on it?")


def unreachable(reason: str) -> bool:
    """Whether what failed means that nothing outside is let through to that address, rather than that it is away for a moment."""
    return bool(re.search(r"Tunnel connection failed|Name or service not known|Temporary failure in name resolution|nodename nor servname|No route to host|Network is unreachable", reason))
