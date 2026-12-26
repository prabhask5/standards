"""What a run says while it runs (ci/standards_ci/live.py): the lines of each test program that are understood,
and that a dashboard which is away, or none at all, changes nothing."""

import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ci"))
from standards_ci import live, providers, shell  # noqa: E402


class Dashboard:
    def __init__(self, test, status=200):
        self.got, outer = [], self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.got.append((self.path, self.headers["Authorization"], body))
                said = json.dumps({"token": "FAKE-run"}).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(said)))
                self.end_headers()
                self.wfile.write(said)

            def do_GET(self):  # GitHub's own service that signs
                outer.got.append((self.path, self.headers["Authorization"], None))
                said = json.dumps({"value": "FAKE-signed"}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(said)))
                self.end_headers()
                self.wfile.write(said)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        test.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_address[1]}"


class Lines(unittest.TestCase):
    def test_each_programs_way_of_saying_it(self):
        for runner, line, want in (
            ("nextest", "        PASS [   0.012s] atlas::suite route::finds_the_way\n", ("atlas::suite route::finds_the_way", "passed", 0.012)),
            ("nextest", "        PASS [   1.500s] ( 12/340) atlas route::is_short", ("atlas route::is_short", "passed", 1.5)),
            ("nextest", "        FAIL [   0.100s] atlas route::is_short", ("atlas route::is_short", "failed", 0.1)),
            ("nextest", "    Starting 340 tests across 4 binaries", None),
            ("go", '{"Action":"pass","Package":"example.com/a/route","Test":"TestWay/short","Elapsed":0.25}', ("route.TestWay/short", "passed", 0.25)),
            ("go", '{"Action":"output","Package":"p","Test":"T","Output":"PASS"}', None),
            ("go", '{"Action":"pass","Package":"p","Elapsed":3}', None),
            ("playwright", "  ✓   1 [desktop] › tests/a.spec.ts:77:1 › opens (3.3s)", ("[desktop] › tests/a.spec.ts:77:1 › opens", "passed", 3.3)),
            ("playwright", "  ✘  12 [phone] › tests/a.spec.ts:7:1 › a (nested) name (120ms)", ("[phone] › tests/a.spec.ts:7:1 › a (nested) name", "failed", 0.12)),
            ("playwright", "  -   3 [desktop] › tests/a.spec.ts:105:1 › only on a phone", ("[desktop] › tests/a.spec.ts:105:1 › only on a phone", "skipped", 0)),
            ("node-test", "  ✔ answers in time (2.5ms)", ("answers in time", "passed", 0.0025)),
            ("vitest", " ✓ tests/a.test.ts (3 tests) 5ms", ("tests/a.test.ts (3 tests)", "passed", 0.005)),
            ("jest", "FAIL src/a.test.js (1.2 s)", ("src/a.test.js", "failed", 1.2)),
            ("pytest", "tests/test_a.py::TestX::test_y PASSED                  [ 10%]", ("tests/test_a.py::TestX::test_y", "passed", 0)),
            ("unittest", "test_adds (tests.test_a.Sums.test_adds) ... ok", ("test_adds (tests.test_a.Sums.test_adds)", "passed", 0)),
            ("ctest", " 3/27 Test  #3: Ring.Wraps ........   Passed    0.02 sec", ("Ring.Wraps", "passed", 0.02)),
            ("ctest", " 4/27 Test  #4: Ring.Fills ........***Failed    0.02 sec", ("Ring.Fills", "failed", 0.02)),
            ("command", "ok", None),
        ):
            got = live.heard(runner, line)
            self.assertEqual(got and (got[0], got[1], round(got[2], 4)), want, line)


class Letters(unittest.TestCase):
    def test_a_jobs_tests_arrive_with_the_runs_own_word(self):
        there = Dashboard(self)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(live, "EVERY", 0.05), \
             mock.patch.dict(os.environ, {live.ADDRESS: there.url + "/", "ACTIONS_ID_TOKEN_REQUEST_URL": there.url + "/sign?v=1", "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "FAKE-ask",
                                          "GITHUB_REPOSITORY": "o/app", "GITHUB_RUN_ID": "7"}):
            plan = Path(d) / "plan.json"
            live.begin(plan.parent / "live.json")
            job = live.follow(plan, {"id": "unit-1", "suite": "unit"}, "nextest")
            shell.run("printf '        PASS [   0.1s] a b\\n\\033[31m        FAIL [   0.2s]\\033[0m a c\\n'", cwd=Path(d), heard=job.line)
            job.close()
        self.assertEqual(there.got[0][:2], ("/sign?v=1&audience=standards-dashboard", "Bearer FAKE-ask"))
        self.assertEqual(there.got[1][:2], ("/hooks/run", "Bearer FAKE-signed"))
        letters = [b for p, word, b in there.got if p == "/hooks/progress" and word == "Bearer FAKE-run"]
        self.assertEqual({(x["repository"], x["run_id"], x["job"], x["suite"]) for x in letters}, {("o/app", 7, "unit-1", "unit")})
        self.assertEqual([t for x in letters for t in x["tests"]], [["a b", "passed", 0.1], ["a c", "failed", 0.2]])
        self.assertTrue(letters[-1]["ended"])

    def test_its_steps_come_before_its_tests(self):
        there = Dashboard(self)
        ready = threading.Event()

        def heard(what):  # what the dashboard was sent, once it says so
            for _ in range(200):
                if any(what(b) for _, _, b in list(there.got)):
                    return True
                ready.wait(0.02)
            return False

        with mock.patch.object(live, "EVERY", 0.02):
            job = live.Live(there.url, "FAKE", {}, "nextest")
            bench = providers.Bench(live=job)
            tries = []

            def second_time():
                if not tries:
                    tries.append(1)
                    raise providers.Failed("the network\nis away")
                self.assertTrue(heard(lambda b: b["doing"] == "crates"), "the step it is at was not said")
            with mock.patch("time.sleep"), mock.patch("builtins.print"):
                bench.step("crates", second_time)
                with self.assertRaises(providers.Failed):
                    bench.step("musl", mock.Mock(side_effect=providers.Failed("FAKE secret in what it printed")), tries=2)
            self.assertTrue(heard(lambda b: any(s[0] == "musl" for s in b["steps"])))
            job.close()
        said = [s for _, _, b in there.got for s in b["steps"]]
        self.assertEqual([(n, ok, n_) for n, _, ok, n_ in said], [("crates", True, 2), ("musl", False, 2)])
        self.assertNotIn("FAKE secret", json.dumps([b for _, _, b in there.got]))
        self.assertEqual([s.name for s in bench.steps], ["crates", "musl"], "the record has them as before")
        self.assertEqual(there.got[-1][2]["doing"], "")

    def test_without_a_dashboard_nothing_is_sent(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ):
            os.environ.pop(live.ADDRESS, None)
            live.begin(Path(d) / "live.json")
            self.assertIsNone(live.follow(Path(d) / "plan.json", {"id": "unit"}, "nextest"))

    def test_one_that_is_away_is_let_be(self):
        there = Dashboard(self, status=502)
        with mock.patch.object(live, "EVERY", 0.01):
            job = live.Live(there.url, "FAKE", {}, "nextest")
            job.post.join(timeout=5)
            job.close()
        self.assertEqual(len(there.got), live.GIVEN_UP)


if __name__ == "__main__":
    unittest.main()
