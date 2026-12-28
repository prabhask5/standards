"""Which suites a change of standards can matter to (ci/affects.py), and how it is known what they use (uses.py)."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ci"))
import affects  # noqa: E402
from standards_ci import job, uses  # noqa: E402

FILES = {
    "ci/standards.py": '''"""x"""
from standards_ci import job, plan, ship


def cmd_job():
    job.run("go")


def cmd_plan():
    plan.plan()


def cmd_ship():
    ship.ship()


STAGES = [cmd_job, cmd_plan]
COMMANDS = [cmd_ship]


def main():
    return STAGES or COMMANDS


if __name__ == "__main__":
    main()
''',
    "ci/standards_ci/__init__.py": "",
    "ci/standards_ci/plan.py": "def plan():\n    return 1\n",
    "ci/standards_ci/ship.py": "def ship():\n    return 1\n",
    "ci/standards_ci/job.py": '''from . import go, rust

LIMIT = 3


def run(runner):
    {"go": go.run, "rust": rust.run}[runner]()
    if LIMIT > 4:
        again()


def again():
    return 2


class Live:
    kind = 1

    def line(self):
        return 1
''',
    "ci/standards_ci/go.py": 'def run():\n    """Runs."""\n    return 1\n\n\ndef never():\n    return 1\n',
    "ci/standards_ci/rust.py": "def run():\n    build()\n\n\ndef build():\n    return 1\n",
    "ci/machine/guest.sh": "x\n", "ci/gateway.py": "def serve():\n    return 1\n", "ci/canary.py": "x = 1\n",
    ".github/workflows/standards.yml": "on: x\n", "docs/a.md": "x\n",
}
CORE = ["standards.py:main", "standards.py:cmd_job", "standards_ci/job.py:run"]
STAGES = ["standards.py:main", "standards.py:cmd_plan", "standards_ci/plan.py:plan"]


def git(root, *args):
    return subprocess.run(["git", "-c", "user.name=alex", "-c", "user.email=alex@example.com", *args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()


class Repository:
    """A standards of a few lines, whose commits are made here."""

    def __init__(self):
        self.root = Path(tempfile.mkdtemp())
        git(self.root, "init", "-q")
        self.old = self.commit(**FILES)

    def commit(self, **files):
        for name, text in files.items():
            p = self.root / name
            if text is None:
                p.unlink()
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", ", ".join(files))
        return git(self.root, "rev-parse", "HEAD")

    def change(self, name, old, new):
        assert old in (self.root / name).read_text(), old
        return self.commit(**{name: (self.root / name).read_text().replace(old, new)})


def record(version, mode="main", stages=STAGES, **suites):
    return {"mode": mode, "standards": version, "uses": list(stages), "jobs": [{"id": n.replace("_", "-"), "suite": n.replace("_", "-"), "standards": version, "uses": [*CORE, *u]} for n, u in suites.items()]}


GO, RUST = ["standards_ci/go.py:run"], ["standards_ci/rust.py:run", "standards_ci/rust.py:build"]
PLANNED = {"go": {"machines": False}, "rust": {"machines": []}, "vms": {"machines": ["ubuntu"]}}


class Affected(unittest.TestCase):
    def setUp(self):
        self.repo = Repository()
        self.lately = affects.seen([record(self.repo.old, go=GO, rust=RUST, vms=GO)])

    def tried(self, sha, lately=None, planned=PLANNED):
        lately = lately or self.lately
        run, all_ = affects.Trial(self.repo.root, self.repo.old, sha, [lately]).suites(planned, lately)
        return "all" if all_ else sorted(run)

    def test_a_change_to_one_runner_leaves_out_who_does_not_use_it(self):
        self.assertEqual(self.tried(self.repo.change("ci/standards_ci/rust.py", "return 1", "return 2")), ["rust"])

    def test_what_changed_is_everything_since_the_version_they_call(self):
        self.repo.change("ci/standards_ci/rust.py", "return 1", "return 2")
        self.assertEqual(self.tried(self.repo.commit(**{"docs/a.md": "y\n"})), ["rust"])
        self.assertEqual(self.tried(self.repo.change("ci/standards_ci/go.py", "    return 1\n\n\ndef never", "    return 3\n\n\ndef never")), ["go", "rust", "vms"])

    def test_a_change_to_the_core_runs_everything(self):
        for name, old, new in (("ci/standards_ci/job.py", "LIMIT > 4", "LIMIT > 5"), ("ci/standards_ci/plan.py", "return 1", "return 2"), (".github/workflows/standards.yml", "x", "y"),
                               ("ci/standards_ci/job.py", "LIMIT = 3", "LIMIT = 9")):
            with self.subTest(name=name, new=new):
                self.setUp()
                self.assertEqual(self.tried(self.repo.change(name, old, new)), "all")

    def test_what_ran_never_or_now_and_then_is_felt_by_whoever_could_call_it(self):
        """A second try after a failure: most runs do not show it, and any could have it."""
        sha = self.repo.change("ci/standards_ci/job.py", "return 2", "return 3")
        self.assertEqual(self.tried(sha), "all")
        v = self.repo.old
        once = affects.seen([record(v, go=GO, rust=RUST, vms=GO), record(v, go=GO, rust=[*RUST, "standards_ci/job.py:again"], vms=GO)])
        self.assertIn("standards_ci/job.py:again", once.now_and_then)
        self.assertEqual(self.tried(sha, once), "all")

    def test_a_file_nothing_maps_runs_everything(self):
        self.assertEqual(self.tried(self.repo.commit(**{"ci/standards_ci/new.py": "def a():\n    return 1\n"})), "all")
        self.setUp()
        self.assertEqual(self.tried(self.repo.commit(**{"ci/other.sh": "x\n"})), "all")
        self.setUp()
        self.assertEqual(self.tried(self.repo.change("ci/gateway.py", "return 1", "return 2")), "all", "a program of its own, which no run tells of")
        self.setUp()
        self.assertEqual(self.tried(self.repo.change("ci/standards_ci/go.py", "never():\n    return 1", "never():\n    return 2")), "all", "a function nobody calls")

    def test_words_and_what_people_do_matter_to_no_suite(self):
        self.assertEqual(self.tried(self.repo.change("ci/standards_ci/go.py", "Runs.", "Runs it.")), [])
        self.assertEqual(self.tried(self.repo.change("ci/standards_ci/ship.py", "return 1", "return 2")), [])

    def test_what_is_put_into_a_virtual_machine_matters_to_who_has_one(self):
        self.assertEqual(self.tried(self.repo.commit(**{"ci/machine/guest.sh": "y\n"})), ["vms"])

    def test_what_is_not_the_pipeline_is_no_change(self):
        self.assertFalse(affects.Change(self.repo.root, self.repo.old, self.repo.commit(**{"docs/a.md": "z\n", "ci/canary.py": "x = 2\n"})).any)

    def test_a_suite_nobody_saw_runs_and_a_repository_nobody_saw_runs_whole(self):
        sha = self.repo.change("ci/standards_ci/rust.py", "return 1", "return 2")
        self.assertEqual(self.tried(sha, planned={**PLANNED, "new": {}}), ["new", "rust"])
        fresh = affects.Seen()
        self.assertTrue(affects.Trial(self.repo.root, self.repo.old, sha, [self.lately, fresh]).suites(PLANNED, fresh)[1])

    def test_a_suite_is_also_compared_with_the_version_it_was_last_seen_with(self):
        """The version they call has a new call in what `go` uses; its last record is from before that."""
        before = self.repo.old
        self.repo.old = self.repo.change("ci/standards_ci/go.py", '"""Runs."""\n    return 1', "from . import rust\n    return rust.build()")
        sha = self.repo.change("ci/standards_ci/rust.py", "return 1", "return 2")
        lately = affects.seen([record(self.repo.old, rust=RUST), record(before, go=GO, rust=RUST, vms=GO)])
        self.assertEqual(self.tried(sha, lately), ["go", "rust", "vms"])

    def test_a_version_that_is_not_known_runs_everything(self):
        lately = affects.seen([record("f" * 40, go=GO, rust=RUST, vms=GO)])
        self.assertEqual(self.tried(self.repo.change("ci/standards_ci/rust.py", "return 1", "return 2"), lately), "all")

    def test_a_class_is_all_its_methods(self):
        c = affects.Change(self.repo.root, self.repo.old, self.repo.change("ci/standards_ci/job.py", "kind = 1", "kind = 2"))
        self.assertIn("standards_ci/job.py:Live.line", c.functions)

    def test_every_file_of_standards_can_be_read(self):
        """The real one: its own files parse, and a function of a runner does not lead to every suite."""
        head = git(ROOT, "rev-parse", "HEAD")
        code = affects.at(ROOT, head)
        self.assertIn("standards_ci/job.py:run", code.source)
        self.assertIn("standards_ci/job.py:run", {c for c, names in code.names.items() if "standards_ci/job.py:_verdicts" in names})


class Used(unittest.TestCase):
    def test_each_job_has_what_it_ran_and_what_it_started_and_the_rest_is_apart(self):
        code = f'''
import sys, json, subprocess, os
sys.path.insert(0, {str(ROOT / "ci")!r})
from standards_ci import uses, history, backends
uses.watch()
history.now()
with uses.Job() as a:
    history.load(None)
    subprocess.run([sys.executable, {str(ROOT / "ci/standards.py")!r}, "--root", ".", "suites"], capture_output=True)
with uses.Job() as b:
    history.now()
history.seconds({{}})
print(json.dumps([sorted(a.names), sorted(b.names), sorted(uses.so_far())]))
'''
        env = {k: v for k, v in os.environ.items() if k != uses.FOLDER}
        a, b, rest = json.loads(subprocess.run([sys.executable, "-c", code], cwd=tempfile.mkdtemp(), env=env, capture_output=True, text=True, check=True).stdout)
        self.assertIn("standards_ci/history.py:load", a)
        self.assertIn("standards.py:cmd_suites", a, "a program of standards that it started")
        self.assertNotIn("standards_ci/history.py:now", a)
        self.assertIn("standards_ci/history.py:now", b, "told of once more for each job")
        self.assertNotIn("standards_ci/history.py:load", b)
        self.assertTrue({"standards_ci/history.py:now", "standards_ci/history.py:seconds"} <= set(rest))
        self.assertNotIn("standards_ci/history.py:load", rest)

    def test_a_record_says_each_name_once(self):
        r = {"uses": ["b"], "jobs": [{"id": "x", "uses": ["a", "b"]}, {"id": "y"}]}
        small = uses.fold(r)
        self.assertEqual((small["functions"], small["uses"], small["jobs"][0]["uses"]), (["a", "b"], [1], [0, 1]))
        self.assertEqual(uses.unfold(small), r)
        self.assertEqual(uses.unfold({"jobs": []}), {"jobs": []}, "one from before")

    def test_a_second_machine_adds_what_it_ran(self):
        first = {"id": "x", "tests": [], "steps": [], "uses": ["a"]}
        self.assertEqual(job.settle(first, {"tests": [], "only": [], "uses": ["b"]})["uses"], ["a", "b"])


if __name__ == "__main__":
    unittest.main()
