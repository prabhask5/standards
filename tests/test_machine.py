"""A machine of GitHub's, its own side, with the smallest host there can be (docs/machines.md). The side of whoever
wants one, and the dashboard between the two, are tested together in dashboard/line_test.go."""

import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "ci"), str(ROOT / "tests/fakes/machine")]
import host as hosting  # noqa: E402
from standards_ci import apple, config, machine, providers  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent / "fakes"))
import somebodys  # noqa: E402

# A key pair made for these tests: it signs nothing else.
P = 2**521 - 1
Q = 2**607 - 1
N, E = P * Q, 65537
D = pow(E, -1, (P - 1) * (Q - 1))
WORKFLOW = "alex/standards/.github/workflows/machine.yml@"


def setUpModule():
    for p in somebodys.settings():
        p.start()
        unittest.addModuleCleanup(p.stop)


def text(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def word(kid="k", **more) -> str:
    """What GitHub would sign for a run."""
    about = {"iss": hosting.ISSUER, "aud": "http://127.0.0.1", "nbf": time.time() - 5, "exp": time.time() + 300, "repository": "alex/atlas", "run_id": "77",
             "event_name": "workflow_dispatch", "job_workflow_ref": WORKFLOW + "refs/tags/v2", **more}
    body = f"{text(json.dumps({'alg': 'RS256', 'kid': kid}).encode())}.{text(json.dumps(about).encode())}"
    size, digest = (N.bit_length() + 7) // 8, hosting.SHA256 + hashlib.sha256(body.encode()).digest()
    padded = b"\x00\x01" + b"\xff" * (size - len(digest) - 3) + b"\x00" + digest
    return f"{body}.{text(pow(int.from_bytes(padded), D, N).to_bytes(size))}"


class Machine(unittest.TestCase):
    WORK = [("echo $MACHINE_SYSTEM; echo ${MACHINE_KEY:-no key}", "linux\nno key"), ("exit 3", "")]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "repo"
        self.root.mkdir()
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        self.want = {"audience": "", "repository": "alex/atlas", "run": "77", "workflow": WORKFLOW}
        self.host = hosting.Host(self.want, lambda: {"k": (N, E)}, self.WORK)
        server = hosting.serve(self.host, 0, "/m/1")
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.origin = f"http://127.0.0.1:{server.server_port}"
        self.want["audience"], self.address = self.origin, f"{self.origin}/m/1"
        env = {"RUNNER_TEMP": self.tmp.name, "GITHUB_REPOSITORY": "alex/atlas", "GITHUB_RUN_ID": "77", "GH_TOKEN": "FAKE", "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "FAKE"}
        for p in (mock.patch.dict(os.environ, env), mock.patch("builtins.print"), mock.patch.object(machine.time, "sleep"),
                  mock.patch.object(machine, "signed", side_effect=lambda audience: word(aud=audience))):
            p.start()
            self.addCleanup(p.stop)

    def hello(self):
        return machine.hello(self.root, "linux", self.address, "s1")

    def states(self):
        return [s["state"] for s in self.host.states]

    def test_from_the_first_word_to_the_last(self):
        self.hello()
        self.assertEqual((self.host.hello["repository"], self.host.hello["run"], self.host.hello["session"], self.host.hello["idle"]), ("alex/atlas", 77, "s1", 600))
        self.assertEqual(machine.run(self.root), "exit")
        self.assertEqual([d["code"] for d in self.host.done], [0, 3])
        self.assertEqual(self.host.done[0]["output"], "linux\nno key\n")
        self.assertEqual((self.states()[-2:], self.host.states[-1]["why"]), (["ready", "ended"], "exit"))
        self.assertEqual(self.host.states[-2]["folder"], str(self.root.resolve()))
        self.assertEqual(machine.close(self.root), 0, self.host.verdict())
        self.assertFalse((Path(self.tmp.name) / "machine").exists(), "its key is gone")

    def test_only_the_run_that_was_asked_for_is_let_in(self):
        for more in ({"repository": "alex/harbor"}, {"run_id": "78"}, {"event_name": "push"}, {"job_workflow_ref": "alex/standards/.github/workflows/standards.yml@refs/tags/v2"},
                     {"aud": "https://elsewhere.example.com"}, {"exp": time.time() - 1}, {"iss": "https://example.com"}, {"kid": "another"}):
            with self.subTest(more=more), mock.patch.object(machine, "signed", side_effect=lambda audience, more=more: word(**{"aud": audience, **more})):
                with self.assertRaisesRegex(machine.Refused, "answered 40[13]"):
                    self.hello()
        good = word(aud=self.origin)
        with mock.patch.object(machine, "signed", return_value=good[:-4] + ("AAAA" if good[-4:] != "AAAA" else "BBBB")), self.assertRaisesRegex(machine.Refused, "401"):
            self.hello()
        self.hello()
        with self.assertRaisesRegex(machine.Refused, "409"):  # a second machine for the same place
            self.hello()

    def test_the_address_is_https_and_nothing_more(self):
        for bad in ("http://dev.example.com/m/1", "https://alex:pw@dev.example.com/m", "https://dev.example.com/m?k=1", "dev.example.com/m", "http://127.0.0.1.example.com:80/m", ""):
            with self.subTest(bad=bad), self.assertRaises(machine.Refused):
                machine.checked(bad)
        self.assertEqual(machine.checked("https://dev.example.com/api/v1/machines/7/"), "https://dev.example.com/api/v1/machines/7")

    def test_a_key_does_not_follow_a_redirect(self):
        class Away(hosting.BaseHTTPRequestHandler):
            seen = []

            def do_POST(self):  # noqa: N802
                self.seen.append(self.path)
                self.send_response(307)
                self.send_header("Location", "/elsewhere")
                self.end_headers()

            log_message = lambda *_: None
        server = hosting.ThreadingHTTPServer(("127.0.0.1", 0), Away)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with self.assertRaises(machine.Refused):
            machine.post(f"http://127.0.0.1:{server.server_port}/state", "FAKE", {})
        self.assertEqual(Away.seen, ["/state"])

    def test_a_session_that_ended_meanwhile_ends_the_machine(self):
        self.hello()
        self.host.gone = True
        self.assertEqual(machine.run(self.root), "cancelled")
        self.assertEqual(self.host.done, [])

    def test_what_cannot_be_got_ready_is_said_and_the_machine_is_there(self):
        (self.root / "package.json").write_text('{"dependencies": {"x": "1"}}')
        (self.root / "a.test.js").write_text("")
        self.hello()
        self.assertEqual(machine.run(self.root), "exit")
        self.assertIn("no lockfile", self.host.states[-2]["lacks"][0])

    def test_a_host_may_bring_a_program_of_its_own(self):
        self.host.program = {"repository": f"{machine.owner()}/atlas", "file": "atlas-worker", "release": "v1.2.0", "args": ["--quiet"]}
        self.hello()
        said = []

        def gh(words, cwd, **_):
            said.append(" ".join(words))
            if "download" in words:
                (cwd / "atlas-worker").write_text('#!/bin/sh\necho "$1 for $MACHINE_ADDRESS"; exit 4\n')
            return subprocess.CompletedProcess(words, 0, "", "")
        real = subprocess.run
        with mock.patch.object(machine.subprocess, "run", side_effect=lambda words, **kw: gh(words, **kw) if words[0] == "gh" else real(words, **kw)):
            self.assertEqual(machine.run(self.root), "failed")
        self.assertEqual(said, [f"gh release download v1.2.0 --repo {machine.owner()}/atlas --pattern atlas-worker --clobber",
                                f"gh attestation verify atlas-worker --repo {machine.owner()}/atlas --signer-workflow {somebodys.REPOSITORY}/.github/workflows/standards.yml"])
        self.assertEqual((self.host.states[-1]["why"], self.host.states[-1]["says"]), ("failed", f"--quiet for {self.address}"))

    def test_no_other_program_is_run(self):
        for bad in ({"repository": "somebody/atlas", "file": "x"}, {"repository": f"{machine.owner()}/atlas", "file": "../x"}, {"repository": f"{machine.owner()}/atlas"},
                    {"repository": f"{machine.owner()}/atlas", "file": "x", "release": "--all"}, {"repository": f"{machine.owner()}/atlas", "file": "x", "args": "rm"}):
            with self.subTest(bad=bad), self.assertRaisesRegex(machine.Refused, "no file of a release"):
                machine.program(bad, self.root)

    def test_a_step_before_it_that_failed_is_said_in_the_end(self):
        self.hello()
        with mock.patch.dict(os.environ, MACHINE_CANCELLED="true"):
            self.assertEqual(machine.close(self.root), 1)
        self.assertEqual(self.host.states[-1]["why"], "cancelled")


class Watch(unittest.TestCase):
    """How `qa` ends: by itself, without work, at the end of the machine's time, and when the run is cancelled."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        self.alive = self.d / "alive"

    def watch(self, script, ends=3600.0, **kw):
        began = time.monotonic()
        with mock.patch.object(machine, "GRACE", 1):
            why, said = machine.watch(["bash", "-c", script], self.d, {**os.environ, "MACHINE_ALIVE": str(self.alive)}, time.time() + ends, self.d / "log", every=0.05, **kw)
        self.assertLess(time.monotonic() - began, 8)
        return why, said

    def test_by_itself(self):
        self.assertEqual(self.watch("echo bye"), ("exit", "bye"))
        self.assertEqual(self.watch("echo oh no; exit 2"), ("failed", "oh no"))

    def test_without_a_command_and_not_while_one_runs(self):
        self.assertEqual(self.watch("sleep 60", idle=0.4)[0], "idle")
        self.assertEqual(self.watch('for i in 1 2 3 4 5 6 7 8; do touch "$MACHINE_ALIVE"; sleep 0.1; done', idle=0.6)[0], "exit")

    def test_a_mac_waits_longer_for_its_first_command(self):
        self.assertEqual(self.watch("sleep 0.9", idle=0.3, first=5)[0], "exit")
        self.assertEqual(self.watch('touch "$MACHINE_ALIVE"; sleep 60', idle=0.3, first=5)[0], "idle")

    def test_at_the_end_of_its_time_also_when_it_does_not_listen(self):
        left = self.d / "left"
        self.assertEqual(self.watch(f"trap '' TERM; (sleep 3; touch {left}) & sleep 60; sleep 60", ends=0.2)[0], "limit")
        time.sleep(2.2)
        self.assertFalse(left.exists(), "what it had started is gone too")

    def test_when_the_run_is_cancelled(self):
        threading.Timer(0.3, lambda: os.kill(os.getpid(), machine.signal.SIGTERM)).start()
        why, said = self.watch("trap 'echo saved; exit 0' TERM; while :; do sleep 0.1; done")
        self.assertEqual((why, said.splitlines()[-1]), ("cancelled", "saved"))


class Needs(unittest.TestCase):
    def test_every_toolchain_of_the_repository_and_the_cache_of_the_heaviest(self):
        got = machine.needs(ROOT, "linux")
        self.assertEqual((got["go"], got["runs_on"], got["docker"], got["machine"]), ("dashboard/go.mod", "ubuntu-24.04", True, True))
        self.assertTrue(got["node"].endswith("package.json"))
        self.assertIn("ms-playwright", got["cache_paths"])
        mac = machine.needs(ROOT, "macos")  # Xcode and an iPhone are what it is for: nobody waits for the rest there
        self.assertEqual((mac["runs_on"], mac["tools"], mac["docker"], mac["cache"], mac["jobs"]), (apple.LABEL, "", False, "", ""))

    def test_it_can_make_the_release_a_suites_machines_install(self):
        """`machine up` of such a suite builds the packages first."""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            (root / "Cargo.toml").write_text('[package]\nname = "x"\n')
            (root / "tests/ci.toml").write_text('version = 2\n[release]\nbinaries = ["x"]\npackages = ["deb", "rpm"]\n[suite.whole]\nrun = "true"\nneeds = ["release"]\n')
            self.assertLessEqual({"cargo-deb", "cargo-generate-rpm"}, set(machine.needs(root, "linux")["tools"].split(",")))
            self.assertNotIn("cargo-deb", machine.needs(root, "macos")["tools"])

    def test_a_mistake_in_ci_toml_is_no_reason_to_have_none(self):
        with mock.patch.object(config, "load", side_effect=config.ConfigError(["suite.x: unknown key"])), mock.patch("builtins.print"):
            self.assertEqual(machine.needs(ROOT, "linux")["go"], "dashboard/go.mod")

    def test_the_workflow_takes_the_same_runners(self):
        said = (ROOT / ".github/workflows/machine.yml").read_text()
        self.assertIn(f"inputs.system == 'macos' && '{machine.SYSTEMS['macos']}' || '{machine.SYSTEMS['linux']}'", said)


class Apple(unittest.TestCase):
    def test_the_newest_iphone(self):
        r = "com.apple.CoreSimulator.SimRuntime."
        listed = {"devices": {r + "iOS-26-4": [{"name": "iPhone 18 Pro", "udid": "old"}], r + "iOS-27-1": [{"name": n, "udid": n} for n in ("iPhone 18", "iPad Pro", "iPhone 18 Pro", "iPhone 18 Pro Max", "iPhone 17 Pro")],
                              r + "watchOS-27-0": [{"name": "iPhone 99 Pro", "udid": "x"}]}}
        self.assertEqual((apple.newest(listed)["udid"], apple.newest(listed)["ios"]), ("iPhone 18 Pro", "27.1"))
        self.assertIsNone(apple.newest({"devices": {}}))

    def test_the_newest_xcode_that_is_out(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("Xcode_27.0.app", "Xcode_27.10.app", "Xcode_27.9.app", "Xcode_27.11_beta_2.app"):
                (Path(d) / name).mkdir()
            (Path(d) / "Xcode_27.12.app").symlink_to(Path(d) / "Xcode_27.11_beta_2.app")
            ctx = machine.Context(root=Path(d), dir=Path(d), out=Path(d), suite=config.Suite(name="x"))
            self.assertEqual(apple.xcode(ctx, Path(d)), f"{d}/Xcode_27.10.app/Contents/Developer")
            with self.assertRaises(providers.Failed):
                apple.xcode(ctx, Path(d) / "Xcode_27.0.app")


if __name__ == "__main__":
    unittest.main()
