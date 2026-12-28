"""What works on a machine (docs/machines.md, The worker), where its host is replaced, and where only a server runs."""

import http.server
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ci"))
import standards  # noqa: E402
from standards_ci import worker  # noqa: E402


class Hosted(unittest.TestCase):
    def setUp(self):
        self.answers = []
        test = self

        class Host(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                status, text = test.answers.pop(0) if len(test.answers) > 1 else test.answers[0]
                self.send_response(status)
                self.send_header("Content-Length", str(len(text)))
                self.end_headers()
                self.wfile.write(text.encode())

            def log_message(self, *_a):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Host)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.host = worker.Host(f"http://127.0.0.1:{server.server_address[1]}", "FAKE")
        slept = mock.patch.object(worker.time, "sleep", lambda _s: None)
        slept.start()
        self.addCleanup(slept.stop)

    def test_while_the_host_is_replaced_a_proxys_404_is_not_its_own(self):
        self.answers = [(404, "404 page not found\n"), (502, "Bad Gateway"), (200, '{"stay": true}')]
        self.assertEqual(self.host.call("POST", "/next", b"{}"), {"stay": True})
        self.answers = [(404, "there is no such machine, or not any more\n")]
        with self.assertRaises(worker.Gone):
            self.host.call("POST", "/next", b"{}")

    def test_it_waits_longer_for_its_host_while_something_runs(self):
        for busy, most in ((False, worker.PATIENCE), (True, worker.AT_WORK)):
            now = [0.0]
            self.answers = [(502, "Bad Gateway")]
            self.host.busy = lambda busy=busy: busy

            def later():
                now[0] += 60
                return now[0]
            with mock.patch.object(worker.time, "monotonic", later), self.assertRaises(worker.Gone):
                self.host.call("POST", "/next", b"{}")
            self.assertTrue(most <= now[0] <= most + 300, f"{busy}: {now[0]}")

    def test_a_command_that_ends_while_the_host_is_away_is_not_forgotten(self):
        now, self.answers = [0.0], [(502, "Bad Gateway")] * 11 + [(200, "{}")]

        def later():
            now[0] += 60
            return now[0]
        self.host.busy = lambda: now[0] < 540
        with mock.patch.object(worker.time, "monotonic", later):
            self.assertEqual(self.host.call("POST", "/came/1", b"{}"), {})


class Alive(unittest.TestCase):
    def test_a_server_alone_keeps_no_machine_up(self):
        with tempfile.TemporaryDirectory() as d:
            alive = Path(d) / "alive"
            w = worker.Worker(worker.Host("http://127.0.0.1:1", "FAKE"), Path(d), alive, {})
            p = subprocess.Popen(["sleep", "30"])
            self.addCleanup(p.wait)
            self.addCleanup(p.kill)
            w.running[1] = p
            w.servers.add(1)
            self.assertFalse(w.host.busy())
            self.assertFalse(alive.exists())
            w.servers.clear()
            self.assertTrue(w.host.busy())
            self.assertTrue(alive.exists())


class Gives(unittest.TestCase):
    """What a command was to keep: what there is of it, and never more than passes."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        (self.root / "dist").mkdir()
        (self.root / "dist/a").write_text("a")
        self.sent = []
        host = worker.Host("http://127.0.0.1:1", "FAKE")
        host.call = lambda method, path, data=None, **_kw: self.sent.append((method, path)) or {}
        self.worker = worker.Worker(host, self.root, self.root / "alive", dict(worker.os.environ))

    def test_one_that_is_missing_takes_nothing_with_it(self):
        self.assertEqual(self.worker.give({"n": 4, "paths": ["dist", "report"], "for": 3}), "report was not there")
        self.assertEqual(self.sent, [("PUT", "/files?n=4")])
        with self.assertRaisesRegex(OSError, "nothing to keep"):
            self.worker.give({"n": 5, "paths": ["report"], "for": 3})
        with self.assertRaises(subprocess.CalledProcessError):  # whoever fetches hears of it
            self.worker.give({"n": 6, "paths": ["dist", "report"]})

    def test_what_is_too_large_is_said_and_not_sent(self):
        with mock.patch.object(worker, "MOST", 10), self.assertRaisesRegex(OSError, "90 MB are the most"):
            self.worker.give({"n": 4, "paths": ["dist"], "for": 3})
        self.assertEqual(self.sent, [])


class Times(unittest.TestCase):
    def test_how_long_one_is_held(self):
        self.assertEqual([standards._long(t) for t in ("30m", "1h", "90s", "0m")], [1800, 3600, 90, 0])
        for text in ("2h", "61m", "half an hour", "30", "-5m"):
            with self.assertRaises(standards.argparse.ArgumentTypeError):
                standards._long(text)


if __name__ == "__main__":
    unittest.main()
