"""Whose failure a failed night is (ci/blame.py), against a GitHub that is a table and a standards of a few commits."""

import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ci"))
import blame  # noqa: E402
import canary  # noqa: E402
from standards_ci import config, github, merged, night  # noqa: E402

TMP = tempfile.TemporaryDirectory(prefix="standards-tests-")
tempfile.tempdir = TMP.name
HERE = "o/standards"


def job(suite, on="", **tests):
    ident = suite + (f"-{on}" if on else "")
    return {"id": ident, "suite": suite, "tests": [{"name": n, "verdict": v} for n, v in tests.items()], "steps": [{"name": "s", "ok": True}]}


class Blame(unittest.TestCase):
    """`o/app` was green with the first version of standards, `v2` has moved three times since, and last night `restore`
    failed on fedora and `unit` too."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.git("init", "-q", "-b", "main")
        self.v = [self.commit(f"ci/standards_ci/a{n}.py", f"Change {n}") for n in range(4)]
        self.version = [self.v[1], self.v[3]]  # what `v2` was, beside where it began
        self.repo = {"full_name": "o/app", "default_branch": "main", "private": False}
        self.records = {1: {"run_id": "1", "commit": "c1", "ended": "2026-12-28T09:00:00Z", "mode": "nightly",
                            "jobs": [job("restore", "fedora", boots="failed", asks="passed"), job("unit", adds="failed"), job("secrets", clean="failed"), job("fine", works="passed")]}}
        self.with_old = {"jobs": [job("restore", "fedora", boots="passed", asks="passed"), job("unit", adds="failed")]}
        self.with_new = {"jobs": [job("restore", "fedora", boots="failed", asks="passed")]}
        self.nights = [{"id": 0, "event": "schedule", "created_at": "2026-12-26T07:23:00Z", **self.uses(self.v[0])}]
        self.trials = {self.v[3]: {"jobs": [job("unit", adds="passed")]}}
        self.started, self.ours, self.written = [], None, []
        self.issue = {"number": 7, "body": night.body("o/app", night.begin(self.records[1], self.v[3]), "the report")}
        for on, name, does in ((github, "get", self.get), (github, "call", self.call), (github, "upsert_issue", self.upsert), (github, "marked", lambda repo, mark: self.issue),
                               (canary, "record", self.record), (canary, "start", self.start), (canary, "end", lambda *a: self.started.append(("end", *a))), (canary, "others_wait", lambda names: False),
                               (canary, "users", lambda here: [self.repo]), (canary, "clone", lambda *a: True),
                               (merged, "_record", lambda repo, r: self.records.get(int(r["id"]))),
                               (night, "exists", lambda root: {"restore@fedora": self.suite("script"), "unit": self.suite("node"), "secrets": self.suite("secrets")})):
            p = mock.patch.object(on, name, side_effect=does)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": HERE, "GITHUB_RUN_ID": "99", "OWN_TOKEN": "FAKE-own"})
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def suite(runner):
        s = mock.Mock(spec=config.Suite)
        s.runner, s.nightly = runner, False
        return s

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=alex", "-c", "user.email=alex@example.com", *args], cwd=self.root, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, name, title):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("def f():\n    return 1\n")
        self.git("add", "-A")
        self.git("commit", "-qm", title)
        return self.git("rev-parse", "HEAD")

    @staticmethod
    def uses(sha):
        return {"referenced_workflows": [{"path": f"{HERE}/.github/workflows/machine.yml@v2", "sha": "other"}, {"path": f"{HERE}/.github/workflows/standards.yml@v2", "sha": sha}]}

    # GitHub

    def get(self, path, **q):
        if path == "repos/o/app/actions/runs/1":
            return {"id": 1, "created_at": "2026-12-28T07:23:00Z", **self.uses(self.v[3])}
        if path.endswith("/ci.yml/runs"):
            return {"workflow_runs": [r for r in self.nights if r["event"] == q["event"]]}
        if m := re.search(r"/commits/(\w+)/status$", path):
            return {"statuses": [{"context": blame.MOVED}] if m[1] in self.version else []}
        if "branch" in q:
            return {"workflow_runs": [{"id": f"trial {v}"} for v in self.trials if q["branch"].endswith(v[:10])]}
        if "head_sha" in q:
            return {"workflow_runs": [{"id": q["head_sha"], "status": "completed"}]}
        raise AssertionError(path)

    def call(self, method, path, body=None):
        self.written.append((method, path))
        self.issue["body"] = body["body"]

    def upsert(self, repo, mark, title, body):
        self.assertEqual((repo, mark, os.environ["GH_TOKEN"]), (HERE, blame.MARK, "FAKE-own"))
        self.ours = body

    def record(self, name, run):
        return {**{f"trial {v}": r for v, r in self.trials.items()}, self.v[0]: self.with_old, self.v[3]: self.with_new}.get(run["id"])

    def start(self, name, base, here, version, suites, commit=""):
        self.started.append((version, suites, commit))
        return version, commit

    def go(self):
        out = io.StringIO()
        was = Path.cwd()
        os.chdir(self.root)
        try:
            with contextlib.redirect_stdout(out), mock.patch.dict(os.environ, {"GH_TOKEN": "FAKE-all"}):
                self.assertEqual(blame.main([], sleep=lambda s: None), 0)
        finally:
            os.chdir(was)
        return out.getvalue()

    # what is found

    def test_what_passes_with_the_version_of_the_last_green_night_and_fails_again_with_todays_is_standards(self):
        self.go()
        ran = [x for x in self.started if x[0] != "end"]
        # (the secret scan reads more at night than when it is asked for, so a pass of it would say nothing)
        self.assertEqual(ran, [(self.v[0], "restore@fedora,unit", "c1"), (self.v[3], "restore@fedora", "c1")])
        self.assertEqual(sum(x[0] == "end" for x in self.started), 2)
        for says in ("### o/app", "- **restore@fedora**: 1 failed\n  - boots", f"from `{self.v[0][:7]}`, which is good, to `{self.v[3][:7]}`"):
            self.assertIn(says, self.ours)
        self.assertNotIn("unit", self.ours)
        state = night.read(self.issue["body"])
        self.assertEqual((list(state["ours"]), state["ours"]["restore@fedora"]["whole"], list(state["left"])), (["restore@fedora"], True, ["restore@fedora", "unit", "secrets"]))
        self.assertIn(f"- ◌ **restore@fedora**: 1 failed in this [run](https://github.com/o/app/actions/runs/1). It {night.OURS}", self.issue["body"])
        self.assertIn("- ❌ **unit**", self.issue["body"])
        self.assertIn("the report", self.issue["body"])

    def test_the_issue_names_each_version_since_and_what_its_trial_left_out(self):
        self.trials[self.v[1]] = {"jobs": [job("restore", boots="passed")]}
        self.records[1]["jobs"][0] = job("unit", boots="failed")
        self.records[1]["jobs"].pop(1)
        self.issue["body"] = night.body("o/app", night.begin(self.records[1], self.v[3]), "")
        self.with_old, self.with_new = {"jobs": [job("unit", boots="passed")]}, {"jobs": [job("unit", boots="failed")]}
        self.go()
        lines = [line for line in self.ours.splitlines() if "/commit/" in line]
        self.assertEqual([line.partition(") ")[2] for line in lines], ["Change 3; Change 2", "Change 1 — its trial left out unit"])

    def test_a_suite_no_trial_runs_is_said_to_be_one(self):
        self.go()
        self.assertEqual(self.ours.count("no trial runs restore@fedora, only a night"), 2)

    def test_it_is_the_repositorys_where_it_fails_with_the_older_version_too_or_only_now_and_then(self):
        for old, new in (({"jobs": [job("restore", "fedora", boots="failed"), job("unit", adds="failed")]}, self.with_new), (self.with_old, {"jobs": [job("restore", "fedora", boots="passed")]}), (None, self.with_new)):
            with self.subTest(old=old, new=new):
                self.issue["body"] = night.body("o/app", night.begin(self.records[1], self.v[3]), "")
                self.with_old, self.with_new = old, new
                self.go()
                self.assertIsNone(self.ours)
                self.assertEqual(night.read(self.issue["body"])["ours"], {})
                self.assertNotIn("standards'", self.issue["body"].partition("The nightly:")[0])

    def test_a_suite_that_has_a_failure_of_its_own_too_stays_the_repositorys(self):
        self.records[1]["jobs"][0] = job("restore", "fedora", boots="failed", asks="failed")
        self.with_old = {"jobs": [job("restore", "fedora", boots="passed", asks="failed")]}
        self.with_new = {"jobs": [job("restore", "fedora", boots="failed", asks="failed")]}
        self.go()
        self.assertIn("1 failed, and more that is its own", self.ours)
        self.assertIn("- ❌ **restore@fedora**", self.issue["body"])

    def test_nothing_is_run_where_the_version_is_the_same_or_no_night_was_green(self):
        for nights in ([], [{**self.nights[0], **self.uses(self.v[3])}], [{**self.nights[0], "created_at": "2026-12-29T07:23:00Z"}]):
            with self.subTest(nights=nights):
                self.nights = nights
                self.go()
                self.assertEqual((self.started, self.ours), ([], None))

    def test_what_was_said_is_not_run_again_and_stays_in_the_issue_until_the_night_is_mended(self):
        self.go()
        self.started, first, self.ours = [], self.ours, None
        self.go()
        self.assertEqual((self.started, self.ours), ([], first))
        state = night.read(self.issue["body"])
        state["left"].pop("restore@fedora")
        self.issue["body"] = night.body("o/app", state, "")
        self.go()
        self.assertIsNone(self.ours)

    def test_a_check_with_a_newer_version_that_still_fails_is_looked_at_again(self):
        self.go()
        state = night.read(self.issue["body"])
        self.issue["body"] = night.body("o/app", {**state, "standards": self.v[2]}, "")
        self.started = []
        self.go()
        self.assertEqual([x[0] for x in self.started if x[0] != "end"][0], self.v[0])

    def test_a_private_repository_is_named_nowhere(self):
        self.repo["private"] = True
        said = self.go()
        for text in (said, self.ours):
            for word in ("o/app", "restore", "boots"):
                self.assertNotIn(word, text)
        self.assertIn("### A private repository", self.ours)

    def test_what_could_not_be_looked_at_closes_nothing(self):
        with mock.patch.object(night, "find", side_effect=github.Error(404, "no")), mock.patch.object(github, "upsert_issue") as told:
            self.assertIn("could not be told", self.go())
            told.assert_not_called()


class Workflow(unittest.TestCase):
    def test_the_tag_leaves_a_trace_on_each_version_it_had(self):
        text = (ROOT / ".github/workflows/canary.yml").read_text()
        self.assertIn("ci/update.py --move", text[text.index("  channel:"):])
        self.assertIn('"context": blame.MOVED', (ROOT / "ci/update.py").read_text())


if __name__ == "__main__":
    unittest.main()
