"""A version is tried with every repository's own tests before the tag moves (ci/canary.py)."""

import base64
import io
import itertools
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "ci"), str(Path(__file__).resolve().parent)]
import affects  # noqa: E402
import canary  # noqa: E402
import test_affects  # noqa: E402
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
            others, label, branch, apps = 3, "ubuntu-24.04", "a-change", 1
            lasts = 0  # minutes each of its own runs goes on for

            def get(self, path, **q):
                if path.endswith("/actions/runs") and "status" in q:
                    self.others -= 1
                    return {"workflow_runs": [{"id": 9, "status": "in_progress", "head_branch": self.branch}] if self.others >= 0 else []}
                got = super().get(path, **q)
                if path.endswith("/actions/runs"):
                    asked[path] = asked.get(path, 0) + 1
                    if asked[path] <= self.lasts:
                        got["workflow_runs"][0]["status"] = "in_progress"
                return got

            def every(self, path, key=None, **q):
                if path.endswith("/runs/2/jobs"):
                    return [{"status": "in_progress"}]
                if path == "user/repos":
                    return [{"full_name": f"o/app{n}", "archived": False, "fork": False, "default_branch": "main", "private": True} for n in range(self.apps)]
                return [{"status": "queued", "labels": [self.label]}] if path.endswith("/runs/9/jobs") else super().every(path, key, **q)

        asked: dict[str, int] = {}

        def slept(until=1, **more):
            asked.clear()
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
            return sum(n < until for n in naps)  # minutes before that many of its runs had begun
        self.assertEqual(slept(), 3)
        self.assertEqual(slept(label="xcode-27"), 0, "a Mac is not what it takes")
        self.assertEqual(slept(branch=canary.BRANCH + "abc"), 0, "its own")
        self.assertEqual(slept(others=10**6), 60, "it begins in the end")
        # (Each of the later ones waited an hour of its own once, and the trial ran out of time.)
        self.assertLess(slept(until=7, apps=7, lasts=20, others=10**6), 90, "an hour is for all of them together")

    def test_what_never_runs_in_a_repository_is_not_tried_there(self):
        runs = [f for f in ("ci/canary.py", "ci/affects.py", "ci/neighbours.py", "ci/supply.py", "docs/x.md", "ci/standards_ci/plan.py", "ci/gateway.py", "actions/job/action.yml") if affects.PIPELINE.match(f)]
        self.assertEqual(runs, ["ci/standards_ci/plan.py", "ci/gateway.py", "actions/job/action.yml"])

    def test_what_fails_only_now_holds_the_tag(self):
        self.assertEqual(self.go(GitHub(said("canary", "adds"), said("main"))), 1)
        self.assertEqual(self.go(GitHub(said("canary", broken=["packages"]), said("main"))), 1)

    def test_what_holds_the_tag_is_said_in_an_issue_that_closes_by_itself(self):
        with tempfile.TemporaryDirectory() as d:
            found, sent = os.path.join(d, "found.json"), []
            both = [("b" * 40, "A second change"), ("c" * 40, "A first change")]
            with mock.patch.object(canary, "merges", return_value=both), mock.patch.object(canary, "likely", return_value=["c" * 40]) as likely:
                self.go(GitHub(said("canary", "adds"), said("main")), "--found", found)
            self.assertEqual(likely.call_args[0][3], [("o/app", "unit")])
            with mock.patch.object(github, "upsert_issue", side_effect=lambda *a: sent.append(a)), mock.patch.object(canary, "merges", return_value=both):
                self.go(GitHub(None), "--tell", found)
                self.go(GitHub(None), "--tell", os.path.join(d, "none"))
                self.go(GitHub(None), "--tell", os.path.join(d, "none"), "--broke")
        self.assertEqual(sent[0][:3], ("o/standards", canary.MARK, canary.TITLE))
        text = sent[0][3]
        self.assertTrue(text.startswith(canary.MARK) and "a private repository: 1 failed" in text)
        self.assertNotIn("o/app", text)
        self.assertIn("- A second change ([`bbbbbbb`](https://github.com/o/standards/commit/" + "b" * 40 + "))\n", text)
        self.assertRegex(text, "- A first change .* \\*\\*It may be this one\\*\\*")
        self.assertIsNone(sent[1][3])
        self.assertIn("could not be tried", sent[2][3])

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
        self.assertEqual([f'part: "{int(SHA[:8], 16)}"' in b["tree"][0]["content"] for _, p, b in gh.sent if p == "trees"], [True, True], "and the same part of a split suite")

    def test_what_fails_there_already_is_theirs(self):
        self.assertEqual(self.go(GitHub(said("canary", "adds"), said("main", "adds"))), 0)

    def test_what_only_its_night_ran_is_known_too_and_the_newest_run_of_a_suite_counts(self):
        """Main was green with nothing left to run, and the night found the suite red with the version it calls."""
        quiet = {"mode": "main", "jobs": []}

        class Nights(GitHub):
            of = {5: quiet, 4: said("nightly", "adds"), 3: said("main")}

            def artifact(self, repo, ident):
                return {"record.json": json.dumps(self.of[ident]).encode()} if ident in self.of else super().artifact(repo, ident)

            def every(self, path, key=None, **q):
                run = int(path.split("/runs/")[1].split("/")[0]) if "/runs/" in path else 0
                return [{"name": "standards-record", "id": run, "expired": False}] if run in self.of else super().every(path, key, **q)

        def go(now, *order):
            gh = Nights(now)
            gh.runs = [{"id": i, "conclusion": "failure" if i == 4 else "success", "head_sha": "head"} for i in order]
            return self.go(gh)

        self.assertEqual(go(said("canary", "adds"), 5, 4, 3), 0)
        self.assertEqual(go(said("canary", "adds", "takes"), 5, 4, 3), 1, "another test of that suite is this version's")
        self.assertEqual(go(said("canary", "adds"), 5, 3, 4), 1, "it passed there since")

    def test_a_repository_that_was_never_green_holds_nothing(self):
        """One that is only being set up fails for reasons of its own, and the others wait for the tag."""
        for before in (None, said("main", "adds")):
            gh = GitHub(said("canary", "adds", "takes"), before)
            gh.runs = [r for r in gh.runs if r["conclusion"] != "success"]
            with mock.patch("sys.stdout", new=io.StringIO()) as log:
                self.assertEqual(self.go(gh), 0)
            self.assertIn("a private repository: fails, and was not green in its last 20 runs either: not compared", log.getvalue())

    def test_where_github_starts_nothing_only_a_repository_that_was_green_holds_the_tag(self):
        class Silent(GitHub):
            def get(self, path, **q):
                return {"workflow_runs": []} if path.endswith("/actions/runs") else super().get(path, **q)

        def go(*conclusions):
            gh, minutes = Silent(None), itertools.count(time.monotonic(), 60)
            gh.runs = [{"id": i, "conclusion": c, "head_sha": "head"} for i, c in enumerate(conclusions)]
            with mock.patch.object(canary.time, "monotonic", lambda: next(minutes)), mock.patch("sys.stdout", new=io.StringIO()) as log:
                return self.go(gh), log.getvalue()

        code, log = go()
        self.assertEqual(code, 0, log)
        self.assertIn("not compared", log)
        code, log = go("success")
        self.assertEqual(code, 1)
        self.assertIn("GitHub started no run in 20 minutes, 3 times", log)

    def test_a_run_github_never_started_is_asked_for_again(self):
        """On a bad day it loses a push. That held a version back which nothing was wrong with."""
        class Loses(GitHub):
            def get(self, path, **q):
                return {"workflow_runs": []} if path.endswith("/actions/runs") and self.tries() < 2 else super().get(path, **q)

        gh, minutes = Loses(said("canary"), said("main"), "success"), itertools.count(time.monotonic(), 60)
        with mock.patch.object(canary.time, "monotonic", lambda: next(minutes)), mock.patch("sys.stdout", new=io.StringIO()) as log:
            self.assertEqual(self.go(gh), 0, log.getvalue())
        self.assertEqual(gh.tries(), 2)
        self.assertIn("a private repository: GitHub started no run in 20 minutes; it is asked again", log.getvalue())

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



class Chosen(unittest.TestCase):
    """What a trial runs is worked out from the change, and what is left out is said."""

    def setUp(self):
        self.repo = test_affects.Repository()
        self.lately = {"alex/atlas": affects.seen([test_affects.record(self.repo.old, go=test_affects.GO, rust=test_affects.RUST, vms=test_affects.VMS)])}
        self.repos = [{"full_name": n, "default_branch": "main", "private": p} for n, p in (("alex/atlas", False), ("alex/diary", True))]
        self.lately["alex/diary"] = affects.seen([test_affects.record(self.repo.old, go=test_affects.GO)])

    def choose(self, sha, plans=None):
        plans = plans or {"alex/atlas": test_affects.PLANNED, "alex/diary": {"go": {}}}
        with mock.patch.object(canary, "planned", lambda r, before=None: plans[r["full_name"]] and canary.Plan(plans[r["full_name"]])), mock.patch.object(canary, "lately", lambda name, base: self.lately[name]):
            return canary.choose(self.repo.root, self.repo.old, sha, self.repos)[0]

    def test_a_change_to_one_runner(self):
        got = self.choose(self.repo.change("ci/standards_ci/rust.py", "return 1", "return 2"))
        self.assertEqual((got["alex/atlas"].suites, got["alex/atlas"].left, got["alex/diary"].run), ("rust", ["go", "vms"], {}))
        text = canary.summary(self.repos, got, [("a", "Rust is built once")])
        self.assertIn("| alex/atlas | `rust`: it uses rust.build | go, vms |", text)
        self.assertIn("| a private repository | 0 suites | 1 suites |", text)
        self.assertIn("Rust is built once", text)
        self.assertNotIn("diary", text)

    def test_a_repository_this_version_cannot_plan_is_run_whole(self):
        got = self.choose(self.repo.change("ci/standards_ci/rust.py", "return 1", "return 2"), {"alex/atlas": None, "alex/diary": {"go": {}}})
        self.assertTrue(got["alex/atlas"].all)

    def test_nothing_is_started_where_nothing_is_run(self):
        gh = GitHub(said("canary"), conclusion="success")
        with mock.patch.multiple(github, every=gh.every, get=gh.get, call=gh.call), mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/standards"}), \
                mock.patch.object(canary, "choose", return_value=({"o/app": canary.Choice(left=["unit"])}, {})), mock.patch.object(affects, "Change", return_value=mock.Mock(any=True)):
            self.assertEqual(canary.main(["--sha", SHA], sleep=lambda s: None), 0)
        self.assertEqual(gh.sent, [])

    def test_only_what_was_chosen_runs_and_whole(self):
        gh = GitHub(said("canary"), conclusion="success")
        with mock.patch.multiple(github, every=gh.every, get=gh.get, call=gh.call), mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/standards"}), \
                mock.patch.object(canary, "choose", return_value=({"o/app": canary.Choice({"unit": "x", "db": "x"})}, {})), mock.patch.object(affects, "Change", return_value=mock.Mock(any=True)):
            self.assertEqual(canary.main(["--sha", SHA], sleep=lambda s: None), 0)
        ci = gh.sent[0][2]["tree"][0]["content"]
        self.assertIn('suite: "db,unit"\n      part: ""', ci)

    def test_the_likely_merge_is_the_one_whose_change_the_failed_suite_uses(self):
        a = self.repo.change("ci/standards_ci/go.py", "Runs.", "Runs it.")
        b = self.repo.change("ci/standards_ci/rust.py", "return 1", "return 2")
        c = self.repo.change("ci/standards_ci/ship.py", "return 1", "return 2")
        covered = [(c, "C"), (b, "B"), (a, "A")]
        self.assertEqual(canary.likely(self.repo.root, covered, self.lately, [("alex/atlas", "rust")]), [b])
        self.assertEqual(canary.likely(self.repo.root, covered, self.lately, []), [], "it is not known what failed")
        self.assertEqual(canary.likely(self.repo.root, covered[1:2], self.lately, [("alex/atlas", "rust")]), [], "there is only one")

    def test_the_merges_it_covers_are_those_that_changed_the_pipeline(self):
        self.repo.change("ci/standards_ci/rust.py", "return 1", "return 2")
        self.repo.commit(**{"docs/a.md": "y\n"})
        sha = self.repo.change("ci/standards_ci/go.py", "Runs.", "Runs it.")
        was = os.getcwd()
        os.chdir(self.repo.root)
        self.addCleanup(os.chdir, was)
        self.assertEqual([t for _, t in canary.merges(self.repo.old, sha)], ["ci/standards_ci/go.py", "ci/standards_ci/rust.py"])

    def test_a_replay_says_what_each_merge_would_have_run_and_runs_nothing(self):
        self.repo.change("ci/standards_ci/rust.py", "return 1", "return 2")
        self.repo.commit(**{"docs/a.md": "y\n"})
        self.repo.change("ci/standards_ci/go.py", "    return 1\n\n", "    return 3\n\n")
        gh, out = GitHub(None), io.StringIO()
        plans = {"alex/atlas": test_affects.PLANNED, "alex/diary": {"go": {}}}
        with mock.patch.multiple(github, every=gh.every, get=gh.get, call=gh.call), mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/standards"}), mock.patch.object(canary, "users", lambda here: self.repos), \
                mock.patch.object(canary, "planned", lambda r, before=None: plans[r["full_name"]] and canary.Plan(plans[r["full_name"]])), mock.patch.object(canary, "lately", lambda name, base: self.lately[name]), mock.patch.object(Path, "cwd", lambda: self.repo.root), \
                mock.patch.object(sys, "stdout", out):
            self.assertEqual(canary.main(["--replay", "2000-01-01"]), 0)
        said = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual([list(s["tried"].get("alex/atlas", {"run": {}})["run"]) for s in said[1:]], [["rust"], [], ["go", "vms"]])
        self.assertEqual(said[-1]["tried"]["a private repository"], {"all": "", "run": 1, "left": 0})
        self.assertEqual(gh.sent, [])
        self.assertNotIn("diary", out.getvalue())

    def test_a_clone_of_it_is_planned_with_this_version(self):
        root = self.repo.root / "alex" / "atlas"
        (root / "tests").mkdir(parents=True)
        (root / "tests/test_a.py").write_text("import unittest\n")
        test_affects.git(root, "init", "-q")
        test_affects.git(root, "add", "-A")
        test_affects.git(root, "commit", "-qm", "x")
        with mock.patch.multiple(github, WEB=f"file://{self.repo.root}", token=lambda: "FAKE"):
            got = canary.planned({"full_name": "alex/atlas"})
            self.assertIn("python-unit", got.suites)
            self.assertEqual(canary.planned({"full_name": "alex/atlas"}, canary.HERE.parent).differs, set(), "the same version plans it the same")
            other = Path(tempfile.mkdtemp())
            (other / "ci").mkdir()
            (other / "ci/standards.py").write_text("import json, sys\njson.dump({'jobs': [{'suite': 'python-unit', 'id': 'x'}]}, open(sys.argv[-1], 'w'))\n")
            self.assertEqual(canary.planned({"full_name": "alex/atlas"}, other).differs, set(got.suites))
            (other / "ci/standards.py").write_text("raise SystemExit(1)\n")
            self.assertEqual(canary.planned({"full_name": "alex/atlas"}, other).differs, set(got.suites), "one that could not plan it")
            (root / "tests/ci.toml").write_text("version = 9\n")
            test_affects.git(root, "add", "-A")
            test_affects.git(root, "commit", "-qm", "y")
            self.assertIsNone(canary.planned({"full_name": "alex/atlas"}))


class Queue(unittest.TestCase):
    """One trial runs, one waits. GitHub does it (`concurrency`); here is GitHub, with the workflow's own settings."""

    ROOT = Path(__file__).resolve().parents[1] / ".github/workflows"

    def day(self, merges, takes, fails=()):
        """`merges`: when each passed here. Gives back each trial as (began, ended, commit), and where v2 went."""
        text = (self.ROOT / "canary.yml").read_text()
        self.assertIn("concurrency:\n  group: canary\n  cancel-in-progress: false\n", text)
        self.assertIn("SHA: ${{ needs.try.outputs.sha }}", text[text.index("\n  channel:"):], "it moves to what was tried")
        passed, trials, tag, clock = [], [], [], None

        class Main:
            @staticmethod
            def get(path, **q):
                if "/compare/" in path:
                    since = int(path.split("/compare/")[1].split("...")[0])
                    return {"status": "ahead" if passed[-1] > since else "identical", "commits": [{"sha": n} for n in range(since + 1, len(merges) + 1)]}
                n = int(path.split("/commits/")[1].split("/")[0])
                return {"check_runs": [{"conclusion": "success"}] if n in passed else []}
        waits = None
        events = [(t, n + 1) for n, t in enumerate(merges)]
        while events or waits is not None or clock is not None:
            if clock is not None and (not events or clock[0] <= events[0][0]):
                now, sha = clock
                trials[-1] = (trials[-1][0], now, sha)
                tag += [] if sha in fails else [sha]
                clock = None
            elif events:
                now, n = events.pop(0)
                passed.append(n)
                waits = n  # a newer one takes the place of the one that waits
            if clock is None and waits is not None:
                with mock.patch.object(github, "get", Main.get):
                    sha = canary.newest("o/standards", waits)
                waits, clock = None, (now + takes, sha)
                trials.append((now, None, sha))
        return trials, tag

    def test_merges_close_together_are_one_trial(self):
        self.assertEqual(self.day([0, 2, 3, 4], takes=60), ([(0, 60, 1), (60, 120, 4)], [1, 4]))

    def test_a_merge_during_a_trial_waits_and_the_trial_ends(self):
        self.assertEqual(self.day([0, 30], takes=60), ([(0, 60, 1), (60, 120, 2)], [1, 2]))

    def test_constant_merges_hold_nothing_up(self):
        trials, tag = self.day(list(range(0, 600, 5)), takes=60)
        self.assertEqual([b - a for a, b, _ in trials], [60] * len(trials))
        self.assertGreaterEqual(len(tag), 10, "it moves every hour")
        self.assertEqual(tag[-1], 120)

    def test_a_failed_trial_moves_nothing_and_the_next_has_it_all(self):
        self.assertEqual(self.day([0, 10, 20], takes=60, fails=[1]), ([(0, 60, 1), (60, 120, 3)], [3]))

    def test_main_does_not_wait_for_a_trial(self):
        text = (self.ROOT / "ci.yml").read_text()
        self.assertIn("gh workflow run canary.yml", text[text.index(f"\n  {canary.STARTS}:"):])
        self.assertNotIn("canary.py --sha", text)

    def test_a_commit_that_did_not_pass_here_is_not_the_newest(self):
        def get(path, **q):
            if "/compare/" in path:
                return {"status": "ahead", "commits": [{"sha": "b"}, {"sha": "c"}]}
            return {"check_runs": [{"conclusion": "success" if "/b/" in path else "skipped"}]}
        with mock.patch.object(github, "get", get):
            self.assertEqual(canary.newest("o/standards", "a"), "b")


if __name__ == "__main__":
    unittest.main()
