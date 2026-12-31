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

WORKFLOW = ".github/workflows/standards.yml"
WORK = """name: ci
on:
  workflow_call:
    inputs:
      mode:
        type: string
env:
  A: 1
jobs:
  # How it is planned.
  plan:
    steps: echo planned
  run:
    name: ${{ matrix.job.id }}
    steps: 1 # what each does
  required:
    steps: echo out
"""
FILES = {
    "ci/standards.py": '''"""x"""
from standards_ci import hired, job, plan, ship


def cmd_job():
    job.run("go")


def cmd_plan():
    plan.plan()


def cmd_ship():
    ship.ship()


def cmd_machine():
    hired.stays()


STAGES = [cmd_job, cmd_plan, cmd_machine]
COMMANDS = [cmd_ship]


def main():
    return STAGES or COMMANDS


if __name__ == "__main__":
    main()
''',
    "ci/standards_ci/__init__.py": "",
    "ci/standards_ci/plan.py": "def plan():\n    return 1\n",
    "ci/standards_ci/hired.py": "def stays():\n    return 1\n",
    "ci/standards_ci/machines.py": "def run():\n    start('gateway.py')\n",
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
    "ci/standards_ci/rust.py": "class Cargo:\n    def __init__(self):\n        self.a = 1\n\n\ndef run():\n    build(Cargo())\n\n\ndef build(_=0):\n    return 1\n",
    "ci/machine/guest.sh": "x\n", "ci/gateway.py": "def main():\n    return 1\n\n\nif __name__ == '__main__':\n    main()\n", "ci/canary.py": "x = 1\n",
    WORKFLOW: WORK, "docs/a.md": "x\n",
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


GO, RUST, VMS = ["standards_ci/go.py:run"], ["standards_ci/rust.py:run", "standards_ci/rust.py:build"], ["standards_ci/go.py:run", "standards_ci/machines.py:run"]
PLANNED = {"go": {"machines": False}, "rust": {"machines": []}, "vms": {"machines": ["ubuntu"]}}


class Affected(unittest.TestCase):
    def setUp(self):
        self.repo = Repository()
        self.lately = affects.seen([record(self.repo.old, go=GO, rust=RUST, vms=VMS)])

    def tried(self, sha, lately=None, planned=PLANNED, differs=None):
        lately = lately or self.lately
        run, all_ = affects.Trial(self.repo.root, self.repo.old, sha, [lately]).suites(planned, lately, differs)
        return "all" if all_ else sorted(run)

    def test_a_change_to_one_runner_leaves_out_who_does_not_use_it(self):
        self.assertEqual(self.tried(self.repo.change("ci/standards_ci/rust.py", "return 1", "return 2")), ["rust"])

    def test_what_changed_is_everything_since_the_version_they_call(self):
        self.repo.change("ci/standards_ci/rust.py", "return 1", "return 2")
        self.assertEqual(self.tried(self.repo.commit(**{"docs/a.md": "y\n"})), ["rust"])
        self.assertEqual(self.tried(self.repo.change("ci/standards_ci/go.py", "    return 1\n\n\ndef never", "    return 3\n\n\ndef never")), ["go", "rust", "vms"])

    def test_a_change_to_the_core_runs_everything(self):
        for name, old, new in (("ci/standards_ci/job.py", "LIMIT > 4", "LIMIT > 5"), (WORKFLOW, "steps: 1 ", "steps: 2 "), (WORKFLOW, "A: 1", "A: 2"),
                               ("ci/standards_ci/job.py", "LIMIT = 3", "LIMIT = 9")):
            with self.subTest(name=name, new=new):
                self.setUp()
                self.assertEqual(self.tried(self.repo.change(name, old, new)), "all")

    def test_what_a_run_does_once_is_shown_by_its_shortest_suite(self):
        """The plan and the report: any suite has a run go through both."""
        for name, old, new in (("ci/standards_ci/plan.py", "return 1", "return 2"), (WORKFLOW, "echo planned", "echo a plan"), (WORKFLOW, "type: string", "type: number"), (WORKFLOW, "echo out", "echo it is out")):
            with self.subTest(new=new):
                self.setUp()
                self.lately.seconds = {"go": 40, "rust": 9, "vms": 700}
                sha = self.repo.change(name, old, new)
                self.assertEqual(self.tried(sha), ["rust"])
                self.assertEqual(self.tried(sha, differs={"vms"}), ["vms"], "and those that are planned in another way, where there are some")
        self.setUp()
        self.assertEqual(self.tried(self.repo.change(WORKFLOW, "# How", "# What")), [], "words of explanation")

    def test_what_is_planned_in_another_way_is_tried(self):
        self.assertEqual(self.tried(self.repo.change("ci/standards_ci/rust.py", "return 1", "return 2"), differs={"go"}), ["go", "rust"])

    def test_what_ran_never_or_now_and_then_is_felt_by_whoever_could_call_it(self):
        """A second try after a failure: most runs do not show it, and any could have it."""
        sha = self.repo.change("ci/standards_ci/job.py", "return 2", "return 3")
        self.assertEqual(self.tried(sha), "all")
        v = self.repo.old
        once = affects.seen([record(v, go=GO, rust=RUST, vms=VMS), record(v, go=GO, rust=[*RUST, "standards_ci/job.py:again"], vms=VMS)])
        self.assertIn("standards_ci/job.py:again", once.now_and_then)
        self.assertEqual(self.tried(sha, once), "all")

    def test_a_new_file_is_felt_by_who_uses_it(self):
        new = {"ci/standards_ci/new.py": "def a():\n    return 1\n\n\nif __name__ == '__main__':\n    a()\n"}
        self.assertEqual(self.tried(self.repo.commit(**new)), [], "nobody")
        self.assertEqual(self.tried(self.repo.change("ci/standards_ci/rust.py", "return 1", "from . import new\n    return new.a()")), ["rust"])

    def test_what_no_run_can_show_starts_none(self):
        self.assertEqual(self.tried(self.repo.change("ci/standards_ci/go.py", "never():\n    return 1", "never():\n    return 2")), [], "a function nobody calls")
        self.assertEqual(self.tried(self.repo.change("ci/standards_ci/hired.py", "return 1", "return 2")), [], "a stage no run was given")

    def test_a_program_of_its_own_is_felt_by_who_starts_it(self):
        self.assertEqual(self.tried(self.repo.change("ci/gateway.py", "return 1", "return 2")), ["vms"])
        self.setUp()
        self.assertEqual(self.tried(self.repo.change("ci/gateway.py", "    main()", "    main(1)")), "all", "and how it starts, by all")

    def test_a_method_is_felt_only_where_there_is_one_of_its_class(self):
        """`x.get()` could be anybody's."""
        self.repo.old = self.repo.commit(**{"ci/standards_ci/go.py": "def run():\n    return {}.get(1)\n", "ci/standards_ci/hired.py": "class Host:\n    def get(self):\n        return 1\n\n\ndef stays():\n    return Host().get()\n"})
        self.lately = affects.seen([record(self.repo.old, go=GO, rust=RUST, vms=VMS)])
        self.assertEqual(self.tried(self.repo.change("ci/standards_ci/hired.py", "return 1", "return 2")), [])
        self.repo.old = self.repo.change("ci/standards_ci/rust.py", "    build(Cargo())", "    from . import hired\n    build(hired.Host())")
        self.lately = affects.seen([record(self.repo.old, go=GO, rust=RUST, vms=VMS)])
        self.assertEqual(self.tried(self.repo.change("ci/standards_ci/hired.py", "return 2", "return 3")), ["go", "vms"], "somebody has one now, and who calls it cannot be told")

    def test_who_makes_one_of_a_class_feels_how_it_is_made(self):
        self.assertEqual(self.tried(self.repo.change("ci/standards_ci/rust.py", "self.a = 1", "self.a = 2")), ["rust"])

    def test_a_file_that_is_no_python_runs_everything(self):
        self.assertEqual(self.tried(self.repo.commit(**{"ci/other.sh": "x\n"})), "all")

    def test_what_python_makes_of_its_files_matters_to_none(self):
        self.assertFalse(affects.Change(self.repo.root, self.repo.old, self.repo.commit(**{"ci/__pycache__/affects.cpython-312.pyc": "made of it"})).any)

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
        lately = affects.seen([record(self.repo.old, rust=RUST), record(before, go=GO, rust=RUST, vms=VMS)])
        self.assertEqual(self.tried(sha, lately), ["go", "rust", "vms"])

    def test_a_version_that_is_not_known_runs_everything(self):
        lately = affects.seen([record("f" * 40, go=GO, rust=RUST, vms=VMS)])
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
