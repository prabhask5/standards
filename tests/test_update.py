"""How a copy of the framework takes a new version, and how the tag moves (ci/update.py): with git as it is, and GitHub played."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ci"))
import update  # noqa: E402
from standards_ci import github, own  # noqa: E402

HERE, OLD, NEW = "alex/my-standards", "a" * 40, "b" * 40


class Copy(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.at = Path(d.name) / "repo"
        self.at.mkdir()
        self.git("init", "-q", "-b", "main")
        (self.at / "standard.toml").write_text('owner = "alex"\n')
        own.write(self.at, HERE, "prabhask5/standards", OLD, "2026.12.01")
        (self.at / "ci/gone.py").write_text("")
        about = json.loads((self.at / own.ABOUT).read_text())
        (self.at / own.ABOUT).write_text(json.dumps({**about, "files": [*about["files"], "ci/gone.py"]}))
        self.first = self.commit("standards 2026.12.01")
        self.git("tag", "v2")
        self.started, self.pointed, self.pushed, self.bad, self.trials = [], [], [], 0, []
        self.real, self.issue = subprocess.run, None
        for p in (mock.patch.object(update, "ROOT", self.at), mock.patch.object(update, "newest", lambda _: (NEW, "2026.12.29")), mock.patch.object(update, "push", self.pushed.append),
                  mock.patch.object(update, "take", self.take), mock.patch.object(github, "call", self.call), mock.patch.object(github, "get", self.get), mock.patch.object(github, "token", lambda: "FAKE"), mock.patch.object(github, "marked", lambda *_: self.issue),
                  mock.patch.object(update.subprocess, "run", self.runs)):
            p.start()
            self.addCleanup(p.stop)

    def git(self, *args):
        who = ("-c", "user.name=a", "-c", "user.email=a@example.com", "-c", "commit.gpgsign=false")
        return subprocess.run(["git", *who, *args], cwd=self.at, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, what):
        self.git("add", "--all")
        self.git("commit", "-q", "-m", what)
        return self.git("rev-parse", "HEAD")

    def runs(self, args, **how):
        return mock.Mock(returncode=self.bad, stdout="alex/atlas: the plan passes with the version it calls now") if "ci/neighbours.py" in args else self.real(args, **how)

    def take(self, framework, sha, version, here):
        own.write(self.at, here, framework, sha, version)
        (self.at / "ci/new.py").write_text("")

    def call(self, how, path, body=None):
        if path.endswith("/dispatches"):
            self.started.append((path.split("/")[-2], body["inputs"]))
        elif "/git/refs" in path:
            self.pointed.append(body["sha"])
        return {}

    def get(self, path, **_):
        if path.endswith("canary.yml/runs"):
            return {"workflow_runs": self.trials}
        return {"commit": {"committer": {"date": "2026-12-29T08:00:00Z"}}}

    def update(self, now=False):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(update.update(HERE, now), 0)
        return out.getvalue()

    def test_a_new_version_is_taken_and_tried_and_the_tag_waits(self):
        said = self.update()
        self.assertIn("Version 2026.12.29 is in", said)
        self.assertEqual(self.git("log", "-1", "--format=%s"), "standards 2026.12.29")
        self.assertFalse((self.at / "ci/gone.py").exists())
        self.assertEqual((self.at / "standard.toml").read_text(), 'owner = "alex"\n')
        head = self.git("rev-parse", "HEAD")
        self.assertEqual((self.started, self.pointed, self.pushed), ([("canary.yml", {"sha": head})], [], ["HEAD:refs/heads/main"]))
        # The same again: it is there. Its trial was cut off, so it is begun again, and left alone while it goes on.
        self.started.clear()
        self.update()
        self.assertEqual(self.started, [("canary.yml", {"sha": head})])
        self.trials = [{"created_at": "2026-12-29T09:00:00Z", "conclusion": "failure"}]
        self.started.clear()
        self.update()
        self.assertEqual(self.started, [])

    def test_what_python_leaves_beside_the_files_is_not_taken_along(self):
        left = self.at / "ci/standards_ci/__pycache__/own.cpython-312.pyc"
        left.parent.mkdir()
        left.write_bytes(b"\0")  # as an update before this one committed it
        self.commit("standards 2026.12.02")
        self.update()
        self.assertEqual([f for f in self.git("ls-files").splitlines() if "__pycache__" in f], [])

    def test_one_that_breaks_a_plan_is_not_even_tried(self):
        self.bad = 1
        told = []
        with mock.patch.object(github, "upsert_issue", lambda *a: told.append(a)):
            self.assertIn("v2 stays where it is", self.update())
        self.assertEqual((self.started, self.pointed, self.pushed), ([], [], []))
        self.assertIn("alex/atlas: the plan", told[0][3])
        # The next hour it is not looked at again, and a later version is.
        self.git("reset", "-q", "--hard", self.first)
        self.issue = {"number": 3, "body": told[0][3]}
        self.assertIn("#3 says why", self.update())
        self.bad, self.issue = 0, {"number": 3, "body": "f" * 40}
        with mock.patch.object(github, "upsert_issue", lambda *a: told.append(a)):
            self.assertIn("is in", self.update())
        self.assertIsNone(told[-1][3])

    def test_who_wants_to_be_asked_is(self):
        (self.at / "standard.toml").write_text('owner = "alex"\n[updates]\nwhen = "when I say so"\n')
        head = self.commit("asked first")
        self.assertIn("Version 2026.12.29 waits for a word of yours", self.update())
        self.assertEqual((self.pointed, self.started), ([head], []))  # the setting itself counts at once
        self.assertIn("is in", self.update(now=True))

    def test_the_tag_goes_to_what_was_tried_and_only_forward(self):
        since = {"status": "ahead", "commits": [{"sha": "s" * 40}], "files": [{"filename": "standard.toml"}]}
        answers = {"v2": {"object": {"sha": OLD}}, f"{OLD}...{NEW}": {"status": "ahead"}, f"{NEW}...main": since}
        with mock.patch.object(github, "get", lambda path, **_: answers[path.rsplit("/", 1)[-1]]), mock.patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()):
            update.move(HERE, NEW)
            self.assertEqual((self.pointed, self.started), (["s" * 40], [("reconcile.yml", {})]))
            since["files"].append({"filename": "ci/new.py"})
            update.move(HERE, NEW)
            self.assertEqual(self.pointed[1:], [NEW])
            answers[f"{OLD}...{NEW}"]["status"] = "behind"
            update.move(HERE, NEW)
            self.assertEqual(self.pointed[2:], [])


if __name__ == "__main__":
    unittest.main()
