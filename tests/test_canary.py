"""A version is tried with every repository's own tests before the tag moves (ci/canary.py)."""

import base64
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ci"))
import canary  # noqa: E402
from standards_ci import github, plan  # noqa: E402

SHA = "abcdef0123456789"
CALLS = base64.b64encode(b"    uses: o/standards/.github/workflows/standards.yml@v2\n").decode()


def said(mode, *failed, broken=()):
    return {"mode": mode, "jobs": [{"suite": "unit", "tests": [{"name": n, "verdict": "failed", "message": "left != right"} for n in failed] + [{"name": "fine", "verdict": "passed"}],
                                    "steps": [{"name": n, "ok": False, "error": "no answer"} for n in broken]}]}


class GitHub:
    """One private repository, `o/app`, whose runs' records are given."""

    def __init__(self, now, before=None, conclusion="failure", again=None):
        self.now, self.before, self.conclusion, self.sent = now, before, conclusion, []
        self.again = again or now  # what the second run says
        self.runs = [{"id": 1, "conclusion": "failure", "head_sha": "head"}, {"id": 0, "conclusion": "success", "head_sha": "older"}]

    def every(self, path, key=None, **q):
        if path == "user/repos":
            return [{"full_name": n, "archived": False, "fork": False, "default_branch": "main", "private": True} for n in ("o/app", "o/notes", "o/standards")]
        if "/runs/2/" in path and self.tries() > 1:
            self.now = self.again
        kept = self.now if "/runs/2/" in path else self.before
        return [{"name": "standards-record", "id": 2 if kept is self.now else 1, "expired": False}] if kept else []

    def get(self, path, **q):
        if path.endswith("ci.yml"):
            if "o/app" in path:
                return {"content": CALLS}
            raise github.Error(404, "no")
        if path.endswith("/actions/workflows/ci.yml/runs"):
            return {"workflow_runs": self.runs}
        if path.endswith("/actions/runs"):
            return {"workflow_runs": [{"id": 2, "status": "completed", "conclusion": self.conclusion, "html_url": "https://github.com/o/app/actions/runs/2"}]}
        return {"object": {"sha": "head"}} if "/ref/" in path else {"tree": {"sha": "t"}}

    def tries(self):
        return sum(m == "POST" and p == "refs" for m, p, _ in self.sent)

    def call(self, method, path, body=None, raw=False):
        self.sent.append((method, path.rsplit("/git/", 1)[-1], body))
        return {"sha": "new"}

    def artifact(self, repo, ident):
        return {"record.json": json.dumps(self.now if ident == 2 else self.before).encode()}


class Canary(unittest.TestCase):
    def go(self, gh, *more):
        with mock.patch.multiple(github, every=gh.every, get=gh.get, call=gh.call, artifact=gh.artifact), mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/standards"}):
            return canary.main(["--sha", SHA, "--always", *more], sleep=lambda s: None)

    def test_a_repository_is_run_at_this_commit_and_its_branch_goes(self):
        gh = GitHub(said("canary"), conclusion="success")
        self.assertEqual(self.go(gh), 0)
        ci = gh.sent[0][2]["tree"][0]["content"]
        self.assertIn(f"uses: o/standards/.github/workflows/standards.yml@{SHA}", ci)
        self.assertIn("mode: canary", ci)
        ref = "refs/heads/standards/run-canary-abcdef0123"
        self.assertEqual([(m, p) for m, p, _ in gh.sent], [("POST", "trees"), ("POST", "commits"), ("DELETE", ref), ("POST", "refs"), ("DELETE", ref)])

    def test_a_newer_version_ends_the_trial_unless_it_is_past_the_half(self):
        class Newer(GitHub):
            def get(self, path, **q):
                if "/compare/" in path:
                    return {"status": "ahead", "files": [{"filename": self.file}]}
                got = super().get(path, **q)
                if path.endswith("/actions/runs"):
                    got["workflow_runs"][0]["status"] = "in_progress" if self.goes_on else "completed"
                return got
        gh = Newer(said("canary"), conclusion="success")
        gh.file, gh.goes_on = "ci/standards.py", True
        self.assertEqual(self.go(gh), canary.OUTDATED)
        self.assertTrue(any(p.endswith("/2/cancel") for _, p, _ in gh.sent))
        self.assertEqual(gh.sent[-1][0], "DELETE")
        gh = Newer(said("canary"), conclusion="success")
        gh.file, gh.goes_on = "docs/x.md", False  # nothing of the pipeline: this version is the newest there is
        self.assertEqual(self.go(gh), 0)

    def many(self, job: str) -> tuple[int, list[str], list[str]]:
        """Eight repositories whose runs go on for some minutes, with a job that is `job`: how many were tried at once at
        most, in which order they began, and what was left. The highest number takes longest."""
        now, order, most = [], [], 0

        class Many(GitHub):
            def every(self, path, key=None, **q):
                if path.endswith("/jobs"):
                    return [{"status": "completed"}, {"status": job}]
                return [{"full_name": f"o/app{n}", "archived": False, "fork": False, "default_branch": "main", "private": False} for n in range(8)] if path == "user/repos" else super().every(path, key, **q)

            def get(self, path, **q):
                name = "/".join(path.split("/")[1:3])
                if path.endswith("ci.yml"):
                    return {"content": CALLS}
                if path.endswith("/actions/workflows/ci.yml/runs"):
                    return {"workflow_runs": [{"run_started_at": "2026-12-27T10:00:00Z", "updated_at": f"2026-12-27T10:0{name[-1]}:00Z"}]}
                if "status" in q:
                    return {"workflow_runs": []}  # nobody else is there
                got = super().get(path, **q)
                if path.endswith("/actions/runs"):
                    asked[name] = asked.get(name, 0) + 1
                    if asked[name] < 9:
                        got["workflow_runs"][0]["status"] = "in_progress"
                return got

            def call(self, method, path, body=None, raw=False):
                nonlocal most
                name = path.split("/git/")[0]
                if path.endswith("/refs"):
                    now.append(name)
                    order.append(name[-1])
                    most = max(most, len(now))
                elif method == "DELETE" and name in now:
                    now.remove(name)
                return super().call(method, path, body, raw)

        asked: dict[str, int] = {}
        self.assertEqual(self.go(Many(said("canary"), conclusion="success")), 0)
        return most, order, now

    def test_a_few_repositories_at_a_time_while_a_job_waits_for_a_machine(self):
        """The machines are the account's: ten repositories at once would leave none for a change that waits."""
        self.assertEqual(self.many("queued"), (canary.AT_ONCE, list("76543210"), []))

    def test_all_of_them_while_there_are_machines_and_the_longest_first(self):
        self.assertEqual(self.many("in_progress"), (8, list("76543210"), []))

    def test_whoever_waits_for_a_machine_goes_first(self):
        class Busy(GitHub):
            others, label, branch = 3, "ubuntu-24.04", "a-change"

            def get(self, path, **q):
                if path.endswith("/actions/runs") and "status" in q:
                    self.others -= 1
                    return {"workflow_runs": [{"id": 9, "status": "in_progress", "head_branch": self.branch}] if self.others >= 0 else []}
                return super().get(path, **q)

            def every(self, path, key=None, **q):
                return [{"status": "queued", "labels": [self.label]}] if path.endswith("/runs/9/jobs") else super().every(path, key, **q)

        def slept(**more):
            gh, naps = Busy(said("canary"), conclusion="success"), []
            for k, v in more.items():
                setattr(gh, k, v)
            now = [0.0]

            def sleep(s):
                naps.append(gh.tries())
                now[0] += s
            with mock.patch.multiple(github, every=gh.every, get=gh.get, call=gh.call, artifact=gh.artifact), mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/standards"}), \
                    mock.patch.object(canary.time, "monotonic", lambda: now[0]):
                self.assertEqual(canary.main(["--sha", SHA, "--always"], sleep=sleep), 0)
            return naps.count(0)  # minutes before its first run began
        self.assertEqual(slept(), 3)
        self.assertEqual(slept(label="xcode-27"), 0, "a Mac is not what it takes")
        self.assertEqual(slept(branch=canary.BRANCH + "abc"), 0, "its own")
        self.assertEqual(slept(others=10**6), 61, "it begins in the end")

    def test_what_never_runs_in_a_repository_is_not_tried_there(self):
        runs = [f for f in ("ci/canary.py", "ci/neighbours.py", "ci/supply.py", "docs/x.md", "ci/standards_ci/plan.py", "ci/gateway.py", "actions/job/action.yml") if canary.PIPELINE.match(f)]
        self.assertEqual(runs, ["ci/standards_ci/plan.py", "ci/gateway.py", "actions/job/action.yml"])

    def test_what_fails_only_now_holds_the_tag(self):
        self.assertEqual(self.go(GitHub(said("canary", "adds"), said("main"))), 1)
        self.assertEqual(self.go(GitHub(said("canary", broken=["packages"]), said("main"))), 1)

    def test_what_holds_the_tag_is_said_in_an_issue_that_closes_by_itself(self):
        with tempfile.TemporaryDirectory() as d:
            found, sent = os.path.join(d, "found.txt"), []
            self.go(GitHub(said("canary", "adds"), said("main")), "--found", found)
            with mock.patch.object(github, "upsert_issue", side_effect=lambda *a: sent.append(a)):
                self.go(GitHub(None), "--tell", found)
                self.go(GitHub(None), "--tell", os.path.join(d, "none"))
        self.assertEqual(sent[0][:3], ("o/standards", canary.MARK, canary.TITLE))
        self.assertTrue(sent[0][3].startswith(canary.MARK) and "a private repository: 1 failed" in sent[0][3])
        self.assertNotIn("o/app", sent[0][3])
        self.assertIsNone(sent[1][3])

    def test_what_fails_once_and_not_again_holds_nothing(self):
        """A test that now and then fails is not this version's; its suite alone is run a second time."""
        gh = GitHub(said("canary", "adds"), said("main"), again=said("one"))
        self.assertEqual(self.go(gh), 0)
        first, second = [b["tree"][0]["content"] for _, p, b in gh.sent if p == "trees"]
        self.assertIn('suite: ""', first)
        self.assertIn('suite: "unit"', second)
        self.assertEqual(self.go(GitHub(said("canary", "adds"), said("main"), again=said("one", "takes"))), 0)
        self.assertEqual(self.go(GitHub(said("canary", "adds", "takes"), said("main"), again=said("one", "takes"))), 1)

    def test_a_run_that_said_nothing_is_run_again_whole(self):
        gh = GitHub(None, said("main"), again=said("one", "adds"))
        self.assertEqual(self.go(gh), 1)
        self.assertEqual(['suite: ""' in b["tree"][0]["content"] for _, p, b in gh.sent if p == "trees"], [True, True])

    def test_what_fails_there_already_is_theirs(self):
        self.assertEqual(self.go(GitHub(said("canary", "adds"), said("main", "adds"))), 0)

    def test_a_repository_that_was_never_green_holds_nothing(self):
        """One that is only being set up fails for reasons of its own, and the others wait for the tag."""
        for before in (None, said("main", "adds")):
            gh = GitHub(said("canary", "adds", "takes"), before)
            gh.runs = [r for r in gh.runs if r["conclusion"] != "success"]
            with mock.patch("sys.stdout", new=io.StringIO()) as log:
                self.assertEqual(self.go(gh), 0)
            self.assertIn("a private repository: fails, and was not green in its last 20 runs either: not compared", log.getvalue())

    def test_what_was_fixed_meanwhile_failed_at_the_commit_that_was_tried(self):
        class Fixed(GitHub):
            def artifact(self, repo, ident):
                return super().artifact(repo, ident) if ident != 3 else {"record.json": json.dumps(said("main")).encode()}

            def every(self, path, key=None, **q):
                return [{"name": "standards-record", "id": 3, "expired": False}] if "/runs/3/" in path else super().every(path, key, **q)

        gh = Fixed(said("canary", "adds"), said("main", "adds"))
        gh.runs.insert(0, {"id": 3, "conclusion": "success", "head_sha": "newer"})
        self.assertEqual(self.go(gh), 0)
        gh = Fixed(said("canary", "adds", "takes"), said("main", "adds"))
        gh.runs.insert(0, {"id": 3, "conclusion": "success", "head_sha": "newer"})
        self.assertEqual(self.go(gh), 1)

    def test_of_a_run_that_was_started_again_the_last_record_counts(self):
        kept = [{"name": "standards-record", "id": i, "expired": False, "created_at": f"2026-12-25T03:{m}:00Z"} for i, m in ((1, "23"), (2, "33"), (3, "02"))]
        with mock.patch.multiple(github, every=lambda *a, **q: kept, artifact=lambda name, i: {"record.json": json.dumps({"id": i}).encode()}):
            self.assertEqual(canary.record("o/app", {"id": 7}), {"id": 2})

    def test_a_run_without_a_record_is_this_versions(self):
        self.assertEqual(self.go(GitHub(None, said("main"))), 1)

    def test_a_private_repository_is_never_named_in_the_log(self):
        with mock.patch("sys.stdout", new=io.StringIO()) as log:
            self.go(GitHub(said("canary", "adds"), said("main")))
            self.go(GitHub(None))
        self.assertIn("a private repository: 1 failed; run 2", log.getvalue())
        for word in ("o/app", "adds", "left != right"):
            self.assertNotIn(word, log.getvalue())

    def test_it_runs_what_main_runs(self):
        self.assertIn("canary", plan.MODES)
        s = plan.Suite("x", run="x", runner="command", nightly=True)
        self.assertTrue(plan.runs_in(s, "canary"))


if __name__ == "__main__":
    unittest.main()
