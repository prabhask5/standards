"""ci/failures.py: the failed tests each test runner names, with the command that runs one alone."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ci"))
import failures  # noqa: E402


def found(text: str) -> list[tuple[str, str, str]]:
    return [(t["name"], t["where"], t["repro"]) for t in failures.failed_tests(text.splitlines(keepends=True))]


class Cargo(unittest.TestCase):
    LOG = """\
     Running unittests src/lib.rs (target/debug/deps/moi-0a1b)
test parse::tests::empty ... ok
     Running tests/backup.rs (target/debug/deps/backup-1a2b)
moi: error: ERROR: dump failed for outline-postgres
test keeps_the_dump ... ok
test drops_nothing ... FAILED

failures:

---- drops_nothing stdout ----
thread 'drops_nothing' panicked at tests/backup.rs:40:5:
assertion `left == right` failed
  left: 1
 right: 0


failures:
    drops_nothing

test result: FAILED. 1 passed; 1 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.10s

     Running tests/suite/main.rs (target/debug/deps/suite-9f9f)
---- monitors::a_type_stays stdout ----
thread 'monitors::a_type_stays' panicked at tests/suite/monitors.rs:3:1:
nope

failures:
    monitors::a_type_stays
   Doc-tests moi
---- src/lib.rs - parse (line 10) stdout ----
Test executable failed (exit status: 101).
"""

    def test_each_failure_with_its_binary_and_lines(self):
        self.assertEqual(found(self.LOG), [
            ("drops_nothing", "tests/backup.rs", "cargo test --test backup -- --exact drops_nothing"),
            ("monitors::a_type_stays", "tests/suite/main.rs", "cargo test --test suite -- --exact monitors::a_type_stays"),
            ("src/lib.rs - parse (line 10)", "doc-tests moi", "cargo test --doc 'src/lib.rs - parse (line 10)'"),
        ])
        first = failures.failed_tests(self.LOG.splitlines(keepends=True))[0]
        self.assertEqual(first["lines"][:2], ["thread 'drops_nothing' panicked at tests/backup.rs:40:5:",
                                              "assertion `left == right` failed"])

    def test_lib_and_bin(self):
        log = "     Running unittests src/main.rs (target/debug/deps/moi-1)\n---- cli::x stdout ----\nboom\n"
        self.assertEqual(found(log)[0][2], "cargo test --bins -- --exact cli::x")
        log = "     Running unittests src/lib.rs (target/debug/deps/moi-1)\n---- a::b stdout ----\n"
        self.assertEqual(found(log)[0][2], "cargo test --lib -- --exact a::b")


class Others(unittest.TestCase):
    def test_nextest(self):
        log = "        PASS [   0.004s] moi::backup keeps\n        FAIL [   0.010s] moi::backup drops_nothing\n  panicked\n"
        self.assertEqual(found(log), [("drops_nothing", "moi::backup",
                                       "cargo nextest run --no-fail-fast -E 'test(=drops_nothing)'")])

    def test_go_with_subtests(self):
        log = """\
=== RUN   TestSleep
--- FAIL: TestSleep (0.20s)
    --- FAIL: TestSleep/when_idle (0.10s)
        vm_test.go:12: still awake
FAIL
FAIL	github.com/x/devbox/tests/go/gateway	1.2s
--- FAIL: TestPool (0.00s)
    pool_test.go:3: full
FAIL	github.com/x/devbox/internal/pool	0.1s
ok  	github.com/x/devbox/tests/go/config	0.3s
"""
        self.assertEqual(found(log), [
            ("TestSleep/when_idle", "github.com/x/devbox/tests/go/gateway",
             "go test -run '^TestSleep$/^when_idle$' github.com/x/devbox/tests/go/gateway"),
            ("TestPool", "github.com/x/devbox/internal/pool", "go test -run '^TestPool$' github.com/x/devbox/internal/pool"),
        ])
        self.assertEqual(failures.failed_tests(log.splitlines(True))[0]["lines"], ["vm_test.go:12: still awake"])

    def test_playwright(self):
        log = """\
  1) [webkit-iphone] › tests/e2e/explore.spec.ts:234:1 › the clock: the hours ──────────────────────

    TimeoutError: locator.click: Timeout 20000ms exceeded.
        at /work/tests/e2e/explore.spec.ts:240:5

  2) tests/e2e/a.spec.ts:3:1 › plain ────────

    Error: expect(received).toBe(expected)

  2 failed
    [webkit-iphone] › tests/e2e/explore.spec.ts:234:1 › the clock: the hours
  10 passed (1.0m)
"""
        self.assertEqual(found(log), [
            ("[webkit-iphone] the clock: the hours", "tests/e2e/explore.spec.ts:234",
             "npx playwright test tests/e2e/explore.spec.ts:234 --project=webkit-iphone"),
            ("plain", "tests/e2e/a.spec.ts:3", "npx playwright test tests/e2e/a.spec.ts:3"),
        ])
        self.assertEqual(failures.failed_tests(log.splitlines(True))[0]["lines"],
                         ["TimeoutError: locator.click: Timeout 20000ms exceeded."])

    def test_vitest_and_jest(self):
        log = " FAIL  tests/unit/dates.test.ts > days > a day in another zone\nAssertionError: expected 1 to be 2\n"
        self.assertEqual(found(log), [("days > a day in another zone", "tests/unit/dates.test.ts",
                                       "npx vitest run tests/unit/dates.test.ts -t 'a day in another zone'")])
        log = "FAIL tests/x.test.js\n  ● sync › sends once\n    expect(1).toBe(2)\n"
        self.assertEqual(found(log), [("sync › sends once", "tests/x.test.js", "npx jest tests/x.test.js -t 'sends once'")])

    def test_pytest_and_unittest(self):
        log = "=== short test summary info ===\nFAILED tests/fix/test_logon.py::test_bad_password - assert 1 == 2\n"
        self.assertEqual(found(log), [("test_bad_password", "tests/fix/test_logon.py",
                                       "python3 -m pytest tests/fix/test_logon.py::test_bad_password")])
        log = ("======================================================================\n"
               "FAIL: test_flaky (test_run.Runner.test_flaky)\n"
               "----------------------------------------------------------------------\n"
               "Traceback (most recent call last):\nAssertionError: 1 != 2\n")
        self.assertEqual(found(log), [("test_flaky", "test_run.Runner", "python3 -m unittest test_run.Runner.test_flaky")])

    def test_node_test(self):
        log = "not ok 3 - routes a path to main\n  ---\n  error: 'expected'\nnot ok 1 - tests/worker.test.mjs\n"
        self.assertEqual([n for n, _, _ in found(log)], ["routes a path to main"])

    def test_gtest_and_ctest(self):
        log = ("[ RUN      ] Engine.MatchesAtTheBestPrice\nengine_test.cpp:40: Failure\nExpected: 10\n"
               "[  FAILED  ] Engine.MatchesAtTheBestPrice (3 ms)\n"
               "The following tests FAILED:\n\t 12 - Dds.Reconnects (Timeout)\n")
        self.assertEqual(found(log), [
            ("Engine.MatchesAtTheBestPrice", "", "ctest --output-on-failure -R '^Engine\\.MatchesAtTheBestPrice$'"),
            ("Dds.Reconnects", "", "ctest --output-on-failure -R '^Dds\\.Reconnects$'"),
        ])
        self.assertEqual(failures.failed_tests(log.splitlines(True))[0]["lines"],
                         ["engine_test.cpp:40: Failure", "Expected: 10"])

    def test_nothing_failed(self):
        log = "test result: ok. 3 passed; 0 failed\nok  \tgithub.com/x\t0.1s\n  10 passed (3s)\n"
        self.assertEqual(found(log), [])


if __name__ == "__main__":
    unittest.main()
