"""After a failed night: what is left of it, what proves a fix, and what is checked when. Against a GitHub that is a
table, and with real repositories of a few files."""

import contextlib
import io
import json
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
import standards  # noqa: E402
from standards_ci import github, history, merged, night, plan  # noqa: E402

TMP = tempfile.TemporaryDirectory(prefix="standards-tests-")
tempfile.tempdir = TMP.name

CI = """version = 2
[suite.restore]
run = "tests/restore.sh {system}"
nightly = { systems = ["debian", "fedora"] }
[suite.long]
run = "tests/long.sh"
nightly = "only"
[suite.other]
run = "tests/other.sh"
"""


def job(ident, suite=None, verdict="passed", ok=True, **more):
    tests = [{"id": "t", "name": f"{ident} works", "seconds": 1, "verdict": verdict, "attempts": 1, "message": "1 != 2"}] if verdict else []
    return {"id": ident, "suite": suite or ident, "tier": 1, "runner_seconds": 5, "queue_seconds": 0, "tests": tests, "steps": [{"name": "s", "owner": "standards", "seconds": 1, "ok": ok}], **more}


class Night(unittest.TestCase):
    """A repository of one file for each suite, and GitHub as a table: its issue, its runs and their records."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.git("init", "-q", "-b", "main")
        self.bad = self.commit(**{"tests/ci.toml": CI, "app.py": "bad", "docs/a.md": "x"})
        self.issue, self.said, self.runs, self.records, self.n = None, [], [], {}, 100
        for name, does in (("get", self.get), ("every", self.every), ("call", self.call)):
            p = mock.patch.object(github, name, side_effect=does)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(merged, "_record", side_effect=lambda repo, r: self.records.get(r["id"]))
        p.start()
        self.addCleanup(p.stop)
        for name, value in (("now", self.now), ):
            p = mock.patch.object(history, name, side_effect=value)
            p.start()
            self.addCleanup(p.stop)

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=alex", "-c", "user.email=alex@example.com", *args], cwd=self.root, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, **files):
        for name, text in files.items():
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.unlink(missing_ok=True) if text is None else p.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-qm", "x", "--allow-empty")
        return self.git("rev-parse", "HEAD")

    def now(self):
        return f"2026-12-27T{self.n // 60:02}:{self.n % 60:02}:00Z"

    # GitHub

    def get(self, path, **q):
        if m := re.search(r"/compare/(\w+)\.\.\.(\w+)$", path):
            has = subprocess.run(["git", "merge-base", "--is-ancestor", m[1], m[2]], cwd=self.root).returncode == 0
            return {"status": "identical" if m[1] == m[2] else "ahead" if has else "diverged"}
        if m := re.search(r"/actions/runs/(\d+)$", path):
            return next(r for r in self.runs if r["id"] == int(m[1]))
        if path.endswith("/ci.yml/runs"):
            return {"workflow_runs": [r for r in reversed(self.runs) if r["event"] == q["event"] and q.get("status") in (None, r["status"])]}
        raise AssertionError(path)

    def every(self, path, key=None, **q):
        if path.endswith("/jobs"):
            return []
        assert path.endswith("/issues"), path
        stranger = {"number": 1, "body": night.MARK + night.note({"run": "1", "left": {}, "fixed": {}}), "user": {"login": "mallory", "type": "User"}}
        return [stranger] + ([self.issue] if self.issue else [])

    def call(self, method, path, body=None):
        if method == "POST" and path.endswith("/issues"):
            self.issue = {"number": 7, "user": {"login": "github-actions[bot]", "type": "Bot"}, **body}
        elif path.endswith("/comments"):
            self.said.append(body["body"])
        elif body.get("state") == "closed":
            self.issue = None
        else:
            assert path.endswith("/issues/7"), path
            self.issue["body"] = body["body"]

    # runs

    def run_(self, mode, jobs, commit=None, version="v1", of="", ends=True, state=None, outcome=None, title=""):
        """A run that ended, with everything the workflow does then; the record's `night`."""
        self.n += 30
        commit, event = commit or self.git("rev-parse", "HEAD"), "push" if mode == "main" else "workflow_dispatch"
        known = {"id": self.n, "event": event, "head_sha": commit, "status": "completed" if ends else "in_progress", "conclusion": state, "created_at": self.now(),
                 "display_title": f"Nightly fix: {title or of}" if of else "Nightly" if mode == "nightly" else "x"}
        self.runs.append(known)
        if not ends or state == "cancelled":
            return None
        d = Path(tempfile.mkdtemp())
        (d / "plan.json").write_text(json.dumps({"mode": mode, "jobs": [], "never_quarantine": [], **({"night": of} if of else {})}))
        for j in jobs:
            (d / "results").mkdir(exist_ok=True)
            (d / "results" / f"{j['id']}.json").write_text(json.dumps(j))
        env = {"GITHUB_REPOSITORY": "alex/atlas", "GITHUB_RUN_ID": str(self.n), "GITHUB_REF": "refs/heads/main", "GITHUB_OUTPUT": str(d / "out"), "GITHUB_STEP_SUMMARY": "",
               "DEFAULT_BRANCH": "main", "STANDARDS_SHA": version, "GITHUB_SERVER_URL": "https://github.com"}
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(io.StringIO()):
            standards.main(["report", "--plan", str(d / "plan.json"), "--results", str(d / "results"), "--out", str(d), "--commit", commit, "--started", self.now(), "--issues"])
            if "night=true" in ((d / "out").read_text() if (d / "out").exists() else ""):
                self.assertEqual(standards.main(["--root", str(self.root), "night", "--record", str(d / "record.json"), "--of", of]), 0)
        record = json.loads((d / "record.json").read_text())
        self.records[self.n] = record
        self.out = dict(line.split("=", 1) for line in (d / "out").read_text().splitlines()) if (d / "out").exists() else {}
        return record.get("night")

    def failed(self, **more):
        """A night in which two suites failed, one on one of its systems."""
        self.run_("nightly", [job("restore-debian", "restore"), job("restore-fedora", "restore", "failed"), job("long", verdict="failed"), job("other")], self.bad, **more)
        self.night = str(self.n)
        return night.read(self.issue["body"])

    def fix(self, *passed, **files):
        """Something is merged, and main's own run ends."""
        self.commit(**(files or {"app.py": f"better {self.n}"}))
        return self.run_("main", [job("other"), *passed])

    def check(self, *jobs, **more):
        return self.run_("one", jobs, of=self.night, **more)

    def test_a_failed_night_writes_down_what_failed_and_where(self):
        got = self.failed()
        self.assertEqual(list(got["left"]), ["long", "restore@fedora"])
        self.assertEqual((got["run"], got["commit"]), (self.night, self.bad))
        self.assertNotIn("check", self.out, "nothing was merged since")

    def test_a_merge_that_can_matter_has_only_what_failed_checked(self):
        self.failed()
        got = self.fix()
        self.assertEqual((got["next"], got["left"]), (["long", "restore@fedora"], ["long", "restore@fedora"]))
        self.assertEqual((self.out["check"], self.out["of"]), ("long, restore@fedora", self.night))
        self.assertIsNotNone(self.issue, "a merge alone clears nothing")

    def test_a_merge_that_cannot_matter_starts_nothing(self):
        self.failed()
        self.assertEqual(self.fix(**{"docs/a.md": "y"})["next"], [])
        self.assertNotIn("check", self.out)

    def test_when_all_have_passed_the_issue_closes_with_the_proof(self):
        self.failed()
        self.fix()
        got = self.check(job("long"), job("restore-fedora", "restore"))
        self.assertEqual((got["left"], sorted(got["fixed"])), ([], ["long", "restore@fedora"]))
        self.assertIsNone(self.issue)
        self.assertIn("**Nightly fixed.**", self.said[-1])
        self.assertIn(f"https://github.com/alex/atlas/actions/runs/{self.n}", self.said[-1])

    def test_what_passed_on_main_or_on_the_pull_request_is_not_checked_again(self):
        self.failed()
        got = self.fix(job("long", reused="55"))
        self.assertEqual((got["next"], got["fixed"]["long"]["run"]), (["restore@fedora"], "55"), "the run that proved it")
        self.failed()
        got = self.fix(job("long"), job("restore-fedora", "restore"))
        self.assertEqual((got["next"], self.issue), ([], None), "no run starts, and it is fixed at once")

    def test_on_another_system_or_in_part_it_proves_nothing(self):
        self.failed()
        got = self.fix(job("restore-debian", "restore"), job("long-1of2", "long"))
        self.assertEqual(got["left"], ["long", "restore@fedora"])

    def test_what_still_fails_stays_and_what_passed_stays_passed(self):
        self.failed()
        self.fix()
        self.check(job("long"), job("restore-fedora", "restore", "failed"))
        body = self.issue["body"]
        self.assertIn("❌ **restore@fedora**: 1 failed", body)
        self.assertIn("✅ **long**", body)
        self.assertIn("1 failed** of", body, "the check's report in place of the night's")
        self.assertNotIn("next", self.out)
        self.assertEqual(self.fix(**{"docs/a.md": "z"})["next"], [], "tried on this code already")
        self.assertEqual(self.fix()["next"], ["restore@fedora"], "only what is left")
        self.check(job("restore-fedora", "restore"))
        self.assertIsNone(self.issue)

    def test_each_of_several_fixes_takes_its_own_off(self):
        self.failed()
        self.fix()
        self.check(job("long"), job("restore-fedora", "restore", "failed"))
        self.fix(job("restore-fedora", "restore"))
        self.assertIsNone(self.issue)

    def test_the_same_commit_proves_nothing_but_with_a_newer_standards(self):
        self.failed()
        got = self.check(job("long"), job("restore-fedora", "restore"), commit=self.bad)
        self.assertEqual(got["fixed"], {}, "a flake")
        got = self.check(job("long"), job("restore-fedora", "restore", "failed"), commit=self.bad, version="v2")
        self.assertEqual((sorted(got["fixed"]), got["left"]), (["long"], ["restore@fedora"]))
        self.assertEqual(self.check(job("restore-fedora", "restore"), commit=self.bad, version="v2")["left"], ["restore@fedora"], "it failed with this one")

    def test_a_commit_without_the_nights_in_its_history_proves_nothing(self):
        self.failed()
        self.git("checkout", "-q", "--orphan", "elsewhere")
        self.assertEqual(self.fix(job("long"))["left"], ["long", "restore@fedora"])

    def test_a_cancelled_check_clears_nothing_and_the_next_fix_checks_all(self):
        self.failed()
        self.fix()
        self.check(state="cancelled")
        self.assertEqual(list(night.read(self.issue["body"])["left"]), ["long", "restore@fedora"])
        self.assertEqual(self.fix()["next"], ["long", "restore@fedora"])

    def test_what_standards_could_not_finish_is_no_failure_and_is_left(self):
        self.failed()
        self.fix()
        got = self.check(job("long"), job("restore-fedora", "restore", None, ok=False))
        self.assertEqual((got["left"], got["next"]), (["restore@fedora"], []))
        self.assertTrue(night.read(self.issue["body"])["held"])
        self.assertIn("1 failed in this [run](https://github.com/alex/atlas/actions/runs/" + self.night, self.issue["body"], "the night's failure, and no new one")

    def test_a_suite_the_night_could_not_finish_has_to_pass_too(self):
        self.run_("nightly", [job("long", verdict="failed"), job("restore-fedora", "restore", None, ok=False)], self.bad)
        self.assertEqual(list(night.read(self.issue["body"])["left"]), ["long", "restore@fedora"])
        self.assertIn("could not be finished", night.body("a/b", night.read(self.issue["body"]), ""))

    def test_a_merge_during_a_check_takes_its_place_only_where_it_matters(self):
        self.failed()
        self.fix()
        self.check(ends=False)
        self.assertEqual(self.fix(**{"docs/a.md": "y"})["next"], [], "the check goes on")
        self.commit(**{"docs/a.md": "z", "app.py": "best"})
        got = self.run_("main", [job("long")])
        self.assertEqual(got["next"], ["restore@fedora"], "the newer commit, and all that is still to be proved")

    def test_a_check_that_no_run_asked_for_goes_on_too(self):
        """The reconciler and the button start one as well. *A suite of 30 minutes on a Mac was ended after 24, by
        main's own run of the same commit, which knew nothing of it.*"""
        self.failed()
        self.commit(**{"app.py": "better"})
        self.check(ends=False, title="long, restore@fedora")
        self.assertEqual(self.run_("main", [job("other")])["next"], [])
        self.assertEqual(self.fix()["next"], ["long", "restore@fedora"], "a newer commit that can matter takes its place")

    def test_one_that_checks_only_a_part_is_replaced_by_one_of_all(self):
        self.failed()
        self.commit(**{"app.py": "better"})
        self.check(ends=False, title="long")
        self.assertEqual(self.run_("main", [job("other")])["next"], ["long", "restore@fedora"])

    def test_the_newer_check_has_all_the_older_one_had(self):
        self.failed()
        self.fix()
        self.check(ends=False)
        with mock.patch.object(night, "touched", return_value=["long"]):
            self.assertEqual(self.fix()["next"], ["long", "restore@fedora"])

    def test_a_check_that_is_about_to_begin_is_not_asked_for_twice(self):
        self.failed()
        self.fix()
        self.n -= 25
        self.assertEqual(self.fix(**{"docs/a.md": "y"})["next"], [])

    def test_a_fix_that_was_merged_while_the_night_ran(self):
        self.commit(**{"app.py": "good"})
        self.assertIsNone(self.run_("main", [job("other"), job("long")]))
        self.run_("nightly", [job("long", verdict="failed"), job("restore-fedora", "restore", "failed")], self.bad)
        got = self.records[self.n]["night"]
        self.assertEqual((list(got["fixed"]), got["next"], self.out["check"]), (["long"], ["restore@fedora"], "restore@fedora"))

    def test_while_main_still_runs_a_newer_commit_that_run_says_it(self):
        self.commit(**{"app.py": "good"})
        self.run_("main", [], ends=False)
        self.run_("nightly", [job("long", verdict="failed")], self.bad)
        self.assertEqual(self.records[self.n]["night"]["next"], [])

    def test_a_suite_that_is_gone_has_nothing_left_to_prove(self):
        self.failed()
        got = self.fix(job("restore-fedora", "restore"), **{"tests/ci.toml": CI.replace("suite.long", "suite.longer")})
        self.assertEqual((got["gone"], got["left"]), (["long"], []))
        self.assertIn("**long** is no longer a suite of this repository", self.said[-1])
        self.bad = self.commit(**{"tests/ci.toml": CI})
        self.failed()
        self.commit(**{"tests/ci.toml": CI.replace("suite.long", "suite.longer")})
        got = self.run_("main", [])
        self.assertEqual(got["next"], ["restore@fedora"])
        self.assertIn("◌ **long**", self.issue["body"])

    def test_what_does_more_at_night_is_not_proved_by_main(self):
        self.commit(**{"tests/ci.toml": CI})
        self.run_("nightly", [job("secrets", verdict="failed")], self.bad)
        self.night = str(self.n)
        self.assertEqual(self.fix(job("secrets"))["next"], ["secrets"])
        self.check(job("secrets"))
        self.assertIsNone(self.issue)

    def test_the_next_night_takes_the_place_of_all_of_it(self):
        self.failed()
        old = self.night
        self.fix()
        self.failed()
        self.assertEqual(self.run_("one", [job("long")], of=old), None, "a check of the night before says nothing")
        self.assertEqual(list(night.read(self.issue["body"])["left"]), ["long", "restore@fedora"])
        self.run_("nightly", [job("long")])
        self.assertIsNone(self.issue)

    def test_an_issue_from_before_it_had_a_list_is_read_from_the_nights_record(self):
        self.failed()
        self.runs[-1]["id"] = self.n
        self.issue["body"] = night.STATE.sub("", self.issue["body"])
        self.assertEqual(self.fix()["next"], ["long", "restore@fedora"])

    def test_what_a_stranger_wrote_is_not_believed(self):
        self.assertIsNone(night.find("alex/atlas")[0])
        self.assertIsNone(self.fix())

    def test_a_tests_name_cannot_end_the_note(self):
        state = {"left": {"a": {"tests": ["x --> <b>"]}}, "fixed": {}}
        self.assertEqual(night.read("x" + night.note(state) + "\n--> y"), state)
        self.assertIsNone(night.read("<!-- standards:night {} -->"))

    def test_a_run_that_cannot_reach_github_ends_as_it_would(self):
        self.failed()
        self.commit(**{"app.py": "good"})
        with mock.patch.object(github, "every", side_effect=github.Error(500, "down")):
            self.assertIsNone(self.run_("main", [job("other")]))
        with mock.patch.object(night, "settle", side_effect=github.Error(500, "down")):
            self.assertIsNone(self.run_("main", [job("other")]))
        self.assertIsNotNone(self.issue)

    def test_a_record_that_is_gone_proves_nothing(self):
        self.commit(**{"app.py": "good"})
        self.run_("main", [job("long")])
        with mock.patch.object(merged, "_record", side_effect=github.Error(410, "expired")):
            self.run_("nightly", [job("long", verdict="failed")], self.bad)
        self.assertEqual(self.records[self.n]["night"]["left"], ["long"])
        self.issue["body"] = night.STATE.sub("", self.issue["body"])
        self.records.clear()
        self.assertIsNone(self.fix(), "of a night whose list and whose record are gone nothing is known")


class Plan(unittest.TestCase):
    def test_several_suites_each_on_its_systems(self):
        root = Path(tempfile.mkdtemp())
        (root / "tests").mkdir()
        (root / "tests/ci.toml").write_text(CI)
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)

        def ids(one):
            return sorted(j["id"] for j in plan.plan(root, "one", one=one)["jobs"])
        self.assertEqual(ids("long, restore@fedora"), ["long", "restore-fedora"])
        self.assertEqual(ids("restore@fedora,restore@debian"), ["restore-debian", "restore-fedora"])
        self.assertEqual(ids("restore"), ["restore-debian"])
        with self.assertRaisesRegex(plan.config.ConfigError, "does not run on arch"):
            ids("long, restore@arch")
        out = root / "out" / "plan.json"
        out.parent.mkdir()
        with contextlib.redirect_stdout(io.StringIO()):
            standards.main(["--root", str(root), "plan", "--mode", "one", "--suite", "gone, restore@fedora", "--night", "9", "--out", str(out)])
        got = json.loads(out.read_text())
        self.assertEqual(([j["id"] for j in got["jobs"]], got["night"]), (["restore-fedora"], "9"), "what the fix took away is no mistake")


if __name__ == "__main__":
    unittest.main()
