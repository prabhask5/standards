"""Scenarios: what the file may say, and how its steps run, on machines that are stood in for. The real ones
are the suite `machines` of tests/ci.toml."""

import io
import shlex
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ci"))
from standards_ci import adapters, config, discover, job, machine, machines, plan, providers, scenario, shell  # noqa: E402
from standards_ci.adapters import scenario as runs  # noqa: E402

GOOD = """
    install = "lamp"
    files = ["lib.sh", "*.py"]
    [[step]]
    on = "old"
    run = "make.sh --all"
    [[step]]
    on = "new"
    copy = "/srv/repo"
    from = "old"
    [[step]]
    on = "old"
    remove = true
    [[step]]
    on = "new"
    run = "echo here"
    only = "fedora"
    [[step]]
    on = "new"
    reboot = true
    [[step]]
    on = "new"
    until = "lamp verify"
    within = 1
    """


class Case(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name).resolve()
        for name in ("make.sh", "lib.sh", "fake.py"):
            self.write(f"tests/e2e/{name}", "")

    def write(self, path, text):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))

    def load(self, text):
        self.write("tests/e2e/s.toml", text)
        return scenario.load(self.root, "tests/e2e/s.toml")


class TheFile(Case):
    def test_it_is_read(self):
        s = self.load(GOOD)
        self.assertEqual(s.machines, ["old", "new"])
        self.assertEqual([f.name for f in s.files], ["lib.sh", "fake.py"])
        self.assertEqual([x.name for x in s.steps], ["old: make.sh --all", "new: /srv/repo from old", "old: is gone", "new: echo here", "new: reboots and comes back", "new: until lamp verify"])
        self.assertEqual(s.systems("ubuntu"), {"old": "ubuntu", "new": "ubuntu"})
        self.assertEqual(s.systems("ubuntu-to-fedora"), {"old": "ubuntu", "new": "fedora"})

    def test_what_is_wrong_is_named(self):
        for text, said in (
            ("", "has no [[step]]"),
            ("setup = 'x'\n[[step]]\non = 'a'\nrun = 'x'\n", "setup: unknown key"),
            ("[[step]]\non = 'a'\nrun = 'x'\nreboot = true\n", "does exactly one of"),
            ("[[step]]\non = 'a'\nrun = 'x'\ntimeout = 5\n", "timeout: unknown key"),
            ("[[step]]\nrun = 'x'\n", "`on` names the machine"),
            ("[[step]]\non = 'a'\nreboot = false\n", "reboot is true"),
            ("[[step]]\non = 'a'\ncopy = '/x'\nfrom = 'a'\n", "`from` another machine"),
            ("files = 'none.sh'\n[[step]]\non = 'a'\nrun = 'x'\n", "nothing is named none.sh"),
        ):
            with self.assertRaises(scenario.Wrong, msg=text) as e:
                self.load(text)
            self.assertIn(said, str(e.exception))

    def test_a_suite_is_its_scenario(self):
        self.load(GOOD)
        self.write("tests/ci.toml", """
            version = 2
            [release]
            binaries = "lamp"
            [suite.restore]
            machines = "tests/e2e/s.toml"
            needs = "release"
            nightly = { systems = ["ubuntu", "ubuntu-to-fedora"], first = "main" }
            """)
        suite = discover.suites(self.root, config.load(self.root))["restore"]
        self.assertEqual((suite.runner, plan.tier(suite)), ("scenario", 3))
        self.assertEqual([j["id"] for j in plan.plan(self.root, "nightly")["jobs"] if j["suite"] == "restore"], ["restore-ubuntu", "restore-ubuntu-to-fedora"])

    def test_a_suites_mistakes_are_named(self):
        self.load(GOOD)
        for suite, said in (('machines = "tests/e2e/none.toml"', "none.toml"), ('machines = "tests/e2e/s.toml"', 'must have "release"'),
                            ('machines = "tests/e2e/s.toml"\nneeds = "release"\nrun = "x"', "a scenario is the whole suite"), ("machines = 3", "the file of a scenario")):
            self.write("tests/ci.toml", f'version = 2\n[release]\nbinaries = "lamp"\n[suite.x]\n{suite}\n')
            with self.assertRaises(config.ConfigError, msg=suite) as e:
                config.load(self.root)
            self.assertIn(said, str(e.exception))


class Stand(machines.Machine):
    """A machine that answers from a table."""

    def __init__(self, host, name, system):
        super().__init__(host, name, system)
        host.did.append(f"{name} is {system}")

    def make(self):
        self.host.did.append(f"make {self.name}")
        if self.host.lost:
            raise providers.Failed("no answer")

    def run(self, command, limit=None, env=None):
        self.host.did.append(f"{self.name}$ {command}")
        self.host.limits.append((command, limit))
        self.host.env = env or self.host.env
        return next((shell.Done(code, said, 0.1, timed_out=code == 124) for word, code, said in self.host.answers if word in command), shell.Done(0, "", 0.1))

    def put(self, file, to, mode=None):
        self.host.did.append(f"{self.name} < {to}")

    def reboot(self):
        self.host.did.append(f"reboot {self.name}")

    def remove(self):
        self.host.did.append(f"remove {self.name}")
        if self in self.host.made:
            self.host.made.remove(self)


class Running(Case):
    def go(self, text=GOOD, system=None, answers=(), lost=False, only=None, limit=None):
        self.load(text)
        suite = config.Suite("restore", machines="tests/e2e/s.toml", runner="scenario")
        self.ctx = adapters.Context(self.root, self.root, self.root, suite, system=system, bench=providers.Bench(), limit=limit)
        host = machines.Host(self.ctx)
        host.did, host.answers, host.lost, host.env, host.limits = [], answers, lost, {}, []
        host.machine = lambda name, sys_: host.made.append(m := Stand(host, name, sys_)) or m
        self.host = host
        carry, runs.PAUSE = machines.carry, 0
        machines.carry = lambda a, b, path: host.did.append(f"{path}: {a.name} to {b.name}") or shell.Done(0, "", 0)
        try:
            return runs.run(self.ctx, only, host=host)
        finally:
            machines.carry = carry

    def test_the_steps_run_in_order_on_machines_made_when_they_are_needed(self):
        out = self.go(system="ubuntu-to-fedora")
        self.assertEqual([t.verdict for t in out.tests], ["passed"] * 5)
        said = [x for x in self.host.did if not x.startswith(("old$ command", "new$ command"))]
        self.assertEqual(said, [
            "old is ubuntu", "make old", "old < /usr/local/bin/lamp", "old < /root/lib.sh", "old < /root/fake.py", "old < /root/make.sh", "old$ /root/make.sh --all",
            "new is fedora", "make new", "new < /usr/local/bin/lamp", "new < /root/lib.sh", "new < /root/fake.py", "/srv/repo: old to new",
            "remove old", "new$ echo here", "reboot new", "new$ lamp verify"])
        self.assertEqual(self.host.env["SYSTEMS"], "ubuntu fedora")

    def test_a_step_for_another_system_is_left_out(self):
        self.go(system="ubuntu")
        self.assertNotIn("new$ echo here", self.host.did)

    def test_the_first_failure_ends_it_with_what_the_machines_say(self):
        out = self.go(answers=[("make.sh", 3, "+ set\nno space left\n"), ("systemctl --failed", 0, "x.service failed\n")])
        t, = out.tests
        self.assertEqual((t.verdict, t.message, t.file, t.command), ("failed", "no space left", "tests/e2e/make.sh", "standards run restore --on ci"))
        self.assertIn("x.service failed", (self.root / "services.log").read_text())

    def test_making_a_machine_takes_nothing_of_the_steps_time(self):
        now = [0.0]
        with mock.patch.object(Stand, "make", lambda m: now.__setitem__(0, now[0] + 700)), mock.patch.object(runs.time, "monotonic", lambda: now[0]):
            self.go(system="ubuntu-to-fedora", limit=1200)
        given = dict(self.host.limits)
        self.assertEqual((given["/root/make.sh --all"], given["echo here"]), (1200, 1200))

    def test_a_step_that_was_ended_says_that_its_time_was_over(self):
        t, = self.go(answers=[("make.sh", 124, "half of it\n")]).tests
        self.assertEqual(t.verdict, "timed-out")
        self.assertRegex(t.message, r"^ran out of time after \d+ s$")

    def test_until_waits_and_then_says_so(self):
        out = self.go(answers=[("lamp verify", 1, "not yet\n")])
        self.assertEqual(out.tests[-1].message, "it did not come true in 1 s")

    def test_a_machine_that_does_not_come_up_is_standards_failure(self):
        providers.time.sleep, old = (lambda *_: None), providers.time.sleep
        self.addCleanup(setattr, providers.time, "sleep", old)
        with self.assertRaises(providers.Failed):
            self.go(lost=True)
        self.assertFalse(self.ctx.bench.steps[-1].ok)

    def test_a_failed_step_runs_again_as_the_whole_of_it(self):
        first = self.go(answers=[("make.sh", 1, "once\n")])
        self.assertEqual(self.go(only=[first.tests[0].id]).tests[0].verdict, "passed")
        later = self.go(only=[first.tests[0].id], answers=[("lamp verify", 1, "")])  # it got further and failed there
        self.assertEqual([(t.id, t.verdict) for t in later.tests], [(first.tests[0].id, "failed")])


class Left(Case):
    """`standards machine up`: the machines of a suite stay for whoever hired the one they are on."""

    def up(self, answers=(), system=""):
        self.load(GOOD)
        self.write("tests/ci.toml", """
            version = 2
            [release]
            binaries = "lamp"
            [suite.restore]
            machines = "tests/e2e/s.toml"
            needs = "release"
            nightly = { systems = ["fedora", "ubuntu"], first = "main" }
            """)

        def provide(ctx, bench, install=True):
            self.host = host = ctx.host = machines.Host(ctx)
            host.did, host.answers, host.lost, host.env, host.limits = [], answers, False, {}, []
            host.machine = lambda name, system: host.made.append(m := Stand(host, name, system)) or m
            bench.undo.append(host.close)

        said = io.StringIO()
        with mock.patch.object(providers, "provide", provide), mock.patch.object(machines, "carry", lambda *a: shell.Done(0, "", 0)), mock.patch.dict("os.environ"), redirect_stdout(said):
            code = machine.up(self.root, "restore", system)
        return code, said.getvalue()

    def test_the_last_one_stays_at_the_end_of_its_steps(self):
        code, said = self.up()
        self.assertEqual((code, [m.name for m in self.host.made]), (0, ["new"]))
        self.assertIn("There is new (fedora): `standards machine run --in new -- …`", said)
        self.assertIn("✓ new: until lamp verify", said)
        self.assertIn("new (ubuntu)", self.up(system="ubuntu")[1])

    def test_where_a_step_fails_it_stays_as_it_was_then(self):
        code, said = self.up(answers=[("make.sh", 1, "no disk")])
        self.assertEqual((code, [m.name for m in self.host.made]), (1, ["old"]))
        self.assertIn("no disk", said)
        self.assertIn("It stands as it was when “old: make.sh --all” failed.", said)

    def test_a_command_goes_into_it_as_a_step_does(self):
        self.assertEqual(shlex.split(machines.inside("new", "lamp status; echo 'a b'")),
                         ["sudo", "incus", "exec", "standards-new", "--cwd", "/root", "--env", f"OUTSIDE={machines.OUTSIDE}", "--", "bash", "-o", "pipefail", "-c", "lamp status; echo 'a b'"])


if __name__ == "__main__":
    unittest.main()
