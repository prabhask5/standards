"""Questions to the dashboard that GitHub carries (ci/standards_ci/post.py): over a real git remote, with somebody
there who answers as the dashboard does (dashboard/post.go)."""

import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ci"))
from standards_ci import hired, post  # noqa: E402


class Carried(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.remote = self.dir / "line.git"
        subprocess.run(["git", "init", "-q", "--bare", str(self.remote)], check=True)
        self.asked, self.over = [], False
        there = threading.Thread(target=self.answers, daemon=True)
        there.start()
        self.addCleanup(there.join, 10)
        self.addCleanup(setattr, self, "over", True)
        p = mock.patch.object(post, "PAUSE", 0.05)
        p.start()
        self.addCleanup(p.stop)

    def git(self, *args, given=None):
        return subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.com", *args], cwd=self.remote, input=given, capture_output=True, check=True).stdout

    def answers(self):
        had = {}
        while not self.over:
            for line in self.git("for-each-ref", "--format=%(objectname) %(refname)", "refs/heads/asks/").decode().splitlines():
                sha, ref = line.split()
                if had.get(ref) == sha:
                    continue
                had[ref] = sha
                ask = json.loads(self.git("show", f"{sha}:ask.json"))
                body = self.git("show", f"{sha}:body") if b"body" in self.git("ls-tree", "--name-only", sha) else None
                self.asked.append((ask["method"], ask["path"], ask["secret"], body))
                status, said = self.says(ask, body)
                lines = [f"100644 blob {self.git('hash-object', '-w', '--stdin', given=c).decode().strip()}\t{n}\n" for n, c in (("answer.json", json.dumps({"n": ask["n"], "status": status}).encode()), ("body", said))]
                made = self.git("commit-tree", self.git("mktree", given="".join(lines).encode()).decode().strip(), "-m", "an answer").decode().strip()
                self.git("update-ref", ref.replace("asks/", "answers/"), made)
            time.sleep(0.02)

    def says(self, ask, body):
        if ask["path"].endswith("/files"):
            return 200, b"\x00\xff" * 1000
        if ask["path"].endswith("/gone"):
            return 404, b"no such machine"
        if ask["path"].endswith("/no"):
            return 409, b"another machine is held"
        return 200, json.dumps({"n": ask["n"], "said": (body or b"").decode()}).encode()

    def closed(self, reason="Tunnel connection failed: 403 Forbidden"):
        """A computer that may not reach the dashboard."""
        opened = mock.Mock(side_effect=urllib.error.URLError(OSError(reason)))
        real = post.Post
        for p in (mock.patch.object(hired.urllib.request, "urlopen", opened), mock.patch.object(hired, "over", None), mock.patch.object(hired.time, "sleep"),
                  mock.patch.object(hired.agents, "owner", lambda: "alex"), mock.patch.object(hired.post, "Post", lambda repo: real(repo, str(self.remote)))):
            p.start()
            self.addCleanup(p.stop)
        return opened

    def test_what_cannot_be_reached_is_asked_over_github(self):
        opened = self.closed()
        at = "https://ci.example.com/hooks/machines/abc"
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(hired.ask("POST", at + "/work?x=1", "FAKE-secret", b"run"), {"n": 1, "said": "run"})
            self.assertEqual(hired.ask("GET", at, "FAKE-secret"), {"n": 2, "said": ""})
        self.assertEqual(self.asked, [("POST", "/hooks/machines/abc/work?x=1", "FAKE-secret", b"run"), ("GET", "/hooks/machines/abc", "FAKE-secret", None)])
        self.assertEqual((opened.call_count, err.getvalue().count("GitHub carries it, over alex/standards-line")), (1, 1))
        file = self.dir / "file"
        hired.ask("GET", at + "/files", "FAKE-secret", to=file)
        self.assertEqual(file.read_bytes(), b"\x00\xff" * 1000)
        big = self.dir / "bundle"
        big.write_bytes(b"\xfe" * 300_000)
        self.assertEqual(hired.ask("PUT", at + "/take", "FAKE-secret", self.file_ok(big))["n"], 4)
        with self.assertRaises(hired.Lost):
            hired.ask("GET", at + "/gone", "FAKE-secret")
        with self.assertRaisesRegex(hired.No, "409: another machine is held"):
            hired.ask("GET", at + "/no", "FAKE-secret")

    def file_ok(self, file):
        self.says = lambda ask, body: (200, b'{"n": 4}') if ask["path"].endswith("/take") and body == file.read_bytes() else (404, b"no such machine") if ask["path"].endswith("/gone") else (409, b"another machine is held")
        return file

    def test_a_dashboard_that_is_only_away_is_waited_for(self):
        opened = self.closed("Connection refused")
        with self.assertRaisesRegex(hired.Refused, "does not answer"):
            hired.ask("GET", "https://ci.example.com/hooks/machines", tries=3)
        self.assertEqual((opened.call_count, self.asked), (3, []))

    def test_without_the_repository_it_says_what_to_allow_and_where(self):
        self.closed()
        with mock.patch.object(hired.post, "Post", side_effect=post.Away("not found")), self.assertRaises(hired.Refused) as e:
            hired.ask("GET", "https://ci.example.com/hooks/machines")
        for words in ("may not reach ci.example.com", "Allow network egress, add ci.example.com to the allowed domains", "alex/standards-line"):
            self.assertIn(words, str(e.exception))


if __name__ == "__main__":
    unittest.main()
