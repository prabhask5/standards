"""The runner of version 2 (ARCHITECTURE.md § Providers and § Adapters): every adapter against its real tool, in small
repositories made here, and what a job makes of what it sees. A tool that is not on this machine skips
its adapter's tests; CI has them all."""

import contextlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ci"))
from standards_ci import adapters, builtin, changes, config, coverage, discover, github, history, job, merged, plan as planner, providers, record, report, runner, shell  # noqa: E402
import standards  # noqa: E402
from standards_ci.adapters import bench, checks, cmake, image, javascript  # noqa: E402

TMP = tempfile.TemporaryDirectory(prefix="standards-tests-")
tempfile.tempdir = TMP.name  # what these tests make goes when they end


def repo(files: dict[str, str], commit: bool = True) -> Path:
    d = Path(tempfile.mkdtemp(prefix="standards-test-"))
    for path, text in files.items():
        p = d / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text).lstrip("\n"))
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=d, check=True)
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    if commit:
        git(d, "commit", "-qm", "first")
    return d


def git(d: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=d, check=True, capture_output=True, text=True).stdout


def go(root: Path, suite: str, **kw) -> dict:
    """Run a suite of a repository and return the job's record, by test id."""
    s = discover.suites(root, config.load(root))[suite]
    r = job.run(root, {"id": suite, "tier": 1, "limit_s": 300, "shard": kw.pop("shard", [1, 1])}, s, Path(tempfile.mkdtemp()), install=False, **kw)
    assert record._check(r, record.JOB, record.OPTIONAL_JOB, "job", found := []) is None and not found, found
    return {**r, "by": {t.get("id"): t for t in r["tests"]}, "state": job.state(r)}


def needs(*tools):
    return unittest.skipUnless(all(shutil.which(t) for t in tools), f"needs {', '.join(tools)}")


DOCKER = shutil.which("docker") and subprocess.run(["docker", "info"], capture_output=True).returncode == 0 and os.environ.get("CI")


PLAYWRIGHT = Path(__file__).resolve().parents[1] / "build/playwright/node_modules/.bin/playwright"


# Fails the first time it runs in a checkout, passes the second.
FLAKY_JS = """
    import { test } from "node:test";
    import { existsSync, writeFileSync } from "node:fs";
    test("comes and goes", () => { if (!existsSync("seen")) { writeFileSync("seen", ""); throw new Error("not yet"); } });
"""


@needs("node")
class Said(unittest.TestCase):
    def test_what_macos_says_of_every_program_is_left_out(self):
        said = "one\nPython(24967) MallocStackLogging: can't turn off malloc stack logging because it was not enabled.\ntwo"
        self.assertEqual(shell.tail(said, 2), "one\ntwo")


class CannotRun(unittest.TestCase):
    """Tests that could not run at all (no simulated iPhone, say) are standards' trouble, and never a suite that passed."""

    def of(self, *answers):
        said = iter(answers)

        def adapter(ctx, only=None):
            now = next(said)
            if isinstance(now, Exception):
                raise now
            return now
        with mock.patch.object(job.adapters, "get", lambda _: adapter), contextlib.redirect_stdout(io.StringIO()):
            return job.run(repo({"a": ""}), {"id": "u"}, config.Suite(name="u", runner="iphone-unit"), Path(tempfile.mkdtemp()), install=False)

    def test_it_is_broken_and_says_why(self):
        with mock.patch.object(job.providers, "provide", lambda *_: None):
            r = self.of(providers.Failed("the iPhone did not start"))
        self.assertEqual((job.state(r), r["tests"], r["steps"][-1]["error"]), ("broken", [], "the iPhone did not start"))

    def test_a_crate_nobody_published_is_the_repositorys(self):
        # Whoever asks for a release before it is out held eighteen machines for an hour, each asking again and again.
        said = "error: failed to select a version for the requirement `lampwork = \"^3.0.0\"`\ncandidate versions found which didn't match: 2.7.0, 2.6.0\nlocation searched: crates.io index\n"
        ctx = mock.Mock(dir=repo({"Cargo.toml": ""}), shell=lambda *_, **__: mock.Mock(ok=False, output=said))
        with self.assertRaises(providers.Theirs) as e:
            providers.crates(ctx)
        self.assertIn("nobody has published", str(e.exception))
        ctx.shell = lambda *_, **__: mock.Mock(ok=False, output="error: failed to download from `https://index.crates.io/3/f/foo`\n")
        self.assertRaises(providers.Failed, providers.crates, ctx)

    def test_what_the_first_run_said_stands_when_the_second_cannot_run(self):
        with mock.patch.object(job.providers, "provide", lambda *_: None):
            r = self.of(adapters.Outcome([adapters.Test("a", "a", 1, "failed"), adapters.Test("b", "b", 1)]), providers.Failed("it is off"))
        self.assertEqual((job.state(r), [t["verdict"] for t in r["tests"]]), ("failed", ["failed", "passed"]))


class Node(unittest.TestCase):
    def setUp(self):
        self.root = repo({
            "package.json": '{"scripts": {"test": "node --test \\"tests/**/*.test.mjs\\""}}',
            "src/sum.mjs": "export const sum = (a, b) => a + b;\n",
            "src/other.mjs": "export const other = 1;\n",
            "tests/sum.test.mjs": """
                import { test, describe, it } from "node:test";
                import assert from "node:assert";
                import { sum } from "../src/sum.mjs";
                test("adds", () => assert.equal(sum(1, 2), 3));
                describe("wrong", () => { it("is told", () => assert.equal(sum(1, 1), 3)); it.skip("later", () => {}); });
            """,
            "tests/other.test.mjs": 'import { test } from "node:test";\nimport "../src/other.mjs";\ntest("other", () => {});\n',
        })

    def test_each_test_by_name_with_its_place_and_command(self):
        r = go(self.root, "js-unit")
        self.assertEqual(r["state"], "failed")
        bad = r["by"]["tests/sum.test.mjs::is told"]
        self.assertEqual((bad["verdict"], bad["file"], bad["line"], bad["attempts"]), ("failed", "tests/sum.test.mjs", 5, 2))
        self.assertIn("expected 3, got 2", bad["message"])
        self.assertEqual(r["by"]["tests/sum.test.mjs::adds"]["verdict"], "passed")
        self.assertEqual(r["by"]["tests/sum.test.mjs::later"]["verdict"], "skipped")
        alone = subprocess.run(bad["command"], shell=True, cwd=self.root, capture_output=True, text=True)
        self.assertNotEqual(alone.returncode, 0)
        self.assertNotIn("adds", alone.stdout.split("failing tests")[0].replace("# adds", ""))

    def test_a_test_that_passes_the_second_time_is_flaky_and_does_not_fail(self):
        root = repo({"package.json": '{"scripts": {"test": "node --test"}}', "tests/a.test.mjs": FLAKY_JS})
        r = go(root, "js-unit")
        self.assertEqual((r["state"], r["tests"][0]["verdict"], r["tests"][0]["attempts"]), ("passed", "flaky", 2))
        self.assertIn("not yet", r["tests"][0]["message"])

    def test_browser_tests_whose_server_did_not_start_are_started_once_more(self):
        """Playwright's words, as it writes them: its report knows only the exit code, the output the reason."""
        fake = r'''#!/bin/sh
            if [ -e started ]; then
              echo '{"suites":[{"specs":[{"title":"adds","file":"a.spec.js","line":1,"tests":[{"status":"expected","results":[{"status":"passed","duration":5}]}]}]}]}' > "$PLAYWRIGHT_JSON_OUTPUT_NAME"
              exit 0
            fi
            TAKEN
            echo '[WebServer] harness: listen tcp 127.0.0.1:47100: bind: address already in use' >&2
            echo '[WebServer] exit status 1' >&2
            echo '{"suites":[],"errors":[{"message":"Error: Process from config.webServer was not able to start. Exit code: 1"}]}' > "$PLAYWRIGHT_JSON_OUTPUT_NAME"
            exit 1
        '''
        for taken, state, verdicts in (("touch started", "passed", ["flaky", "passed"]), ("", "failed", ["failed"])):
            root = repo({"package.json": '{"scripts": {"test:e2e": "playwright test"}}', "node_modules/.bin/playwright": textwrap.dedent(fake).replace("TAKEN", taken)})
            (root / "node_modules/.bin/playwright").chmod(0o755)
            r = job.run(root, {"id": "e2e"}, config.Suite(name="e2e", runner="playwright"), Path(tempfile.mkdtemp()), install=False)
            self.assertEqual((job.state(r), [t["verdict"] for t in r["tests"]]), (state, verdicts), r)
            self.assertEqual(r["tests"][0]["message"], "harness: listen tcp 127.0.0.1:47100: bind: address already in use")

    @unittest.skipUnless(PLAYWRIGHT.exists() or os.environ.get("STANDARDS"), "npm install --prefix build/playwright @playwright/test")
    def test_browser_tests_are_shared_out_by_what_their_files_take(self):
        """With Playwright itself; no test of these asks for a browser."""
        spec = 'import { test } from "@playwright/test";\ntest("adds › up", () => {});\ntest.describe("more", () => { test("adds", () => {}); });\n'
        settings = """
            import { defineConfig } from "@playwright/test";
            export default defineConfig({ testDir: "e2e", workers: 1, fullyParallel: ALL, projects: [
              { name: "sign in", testMatch: /setup\\.ts/ }, { name: "phone", dependencies: ["sign in"], testMatch: /spec\\.ts/ }, { name: "desk", testMatch: /spec\\.ts/ }] });
            """
        for every, jobs in (("false", 5), ("false", 8), ("true", 3)):
            root = repo({"package.json": '{"scripts": {"test:e2e": "playwright test"}}', "playwright.config.ts": settings.replace("ALL", every), "e2e/setup.ts": spec,
                         "e2e/a.spec.ts": spec, "e2e/deep/b.spec.ts": spec, "e2e/c.spec.ts": spec})
            (root / "node_modules").symlink_to(PLAYWRIGHT.parents[1])
            past = {f"e2e/{f}.spec.ts:{n}@{p}": planner.optimize.TestHistory(durations=[9.0 if p == "phone" else 1.0]) for f in ("a", "deep/b", "c") for n in (2, 3) for p in ("phone", "desk")}
            parts = []
            for n in range(1, jobs + 1):
                r = job.run(root, {"id": f"e2e-{n}of{jobs}", "shard": [n, jobs]}, config.Suite(name="e2e", runner="playwright"), Path(tempfile.mkdtemp()), install=False, history=past)
                self.assertEqual(job.state(r), "passed", r)
                parts.append({t["id"] for t in r["tests"] if not t["id"].endswith("@sign in")})
            self.assertEqual(sorted(x for p in parts for x in p), sorted(past), "each test in one part")
            if jobs == 5:
                self.assertEqual([len({x.rpartition("@")[2] for x in p}) for p in parts], [1] * 5)
                self.assertEqual([len(p) for p in parts], [2, 2, 2, 4, 2], "a file on the phone alone; two of the desk's together, and one with what signs in")
            elif jobs == 8:
                self.assertEqual(sorted(len(p) for p in parts), [0, 0, 2, 2, 2, 2, 2, 2], "one part signs in, and one has nothing left to do")

    def test_what_nodes_assertion_compared_is_said_first(self):
        root = repo({"package.json": '{"scripts": {"test": "node --test"}}', "tests/a.test.mjs":
                     'import assert from "node:assert/strict";\nimport { test } from "node:test";\n'
                     'test("words", () => assert.equal("left", "right"));\ntest("numbers", () => assert.equal(2, 3));\n'
                     'test("a list", () => assert.deepEqual(["a"], ["b"]));\n'})
        got = {t["name"].split(" › ")[-1]: t["message"] for t in go(root, "js-unit")["tests"]}
        self.assertEqual((got["words"], got["numbers"]), ("expected 'right', got 'left'", "expected 3, got 2"))
        self.assertEqual(got["a list"], "expected [ 'b' ], got [ 'a' ]")

    def test_a_file_that_does_not_load_is_a_failure_of_that_file(self):
        root = repo({"package.json": '{"scripts": {"test": "node --test"}}', "tests/a.test.mjs": 'import "./gone.mjs";\n',
                     "tests/b.test.mjs": 'import { test } from "node:test";\ntest("b", () => {});\n'})
        r = go(root, "js-unit")
        self.assertEqual([t["verdict"] for t in r["tests"]], ["failed", "passed"])
        self.assertIn("gone.mjs", r["tests"][0]["output"])

    def test_only_the_tests_a_change_can_affect(self):
        self.assertEqual({t["file"] for t in go(self.root, "js-unit", related=["src/other.mjs"])["tests"]}, {"tests/other.test.mjs"})
        # A file nothing imports may be read at run time: everything runs.
        (self.root / "src/data.json").write_text("{}")
        self.assertEqual({t["file"] for t in go(self.root, "js-unit", related=["src/data.json"])["tests"]}, {"tests/other.test.mjs", "tests/sum.test.mjs"})

    def test_the_parts_of_a_split_suite_run_everything_once(self):
        seen = [t["id"] for i in (1, 2) for t in go(self.root, "js-unit", shard=[i, 2])["tests"]]
        self.assertEqual(len(seen), len(set(seen)))
        self.assertEqual({x.partition("::")[0] for x in seen}, {"tests/other.test.mjs", "tests/sum.test.mjs"})

    def test_a_test_that_never_ends_is_stopped_and_said(self):
        root = repo({"package.json": '{"scripts": {"test": "node --test"}}',
                     "tests/a.test.mjs": 'import { test } from "node:test";\ntest("hangs", () => new Promise((r) => setInterval(() => {}, 1000)));\n'})
        r = go(root, "js-unit", limit=2)
        self.assertEqual(r["state"], "failed")
        self.assertIn("did not run to its end", r["tests"][-1]["message"])


class Python(unittest.TestCase):
    def test_failures_subtests_skips_and_errors(self):
        root = repo({"tests/test_a.py": """
            import unittest
            class A(unittest.TestCase):
                def test_ok(self): pass
                def test_bad(self): self.assertEqual(1, 2)
                @unittest.skip("not here")
                def test_skipped(self): pass
                def test_parts(self):
                    for i in range(3):
                        with self.subTest(i=i): self.assertNotEqual(i, 1)
        """})
        r = go(root, "python-unit")
        self.assertEqual({k: t["verdict"] for k, t in r["by"].items()},
                         {"test_a.A.test_ok": "passed", "test_a.A.test_bad": "failed", "test_a.A.test_skipped": "skipped", "test_a.A.test_parts": "failed"})
        bad = r["by"]["test_a.A.test_bad"]
        self.assertEqual((bad["file"], bad["line"], bad["message"]), ("tests/test_a.py", 4, "AssertionError: 1 != 2"))

    def test_a_module_that_does_not_import_is_named(self):
        r = go(repo({"tests/test_a.py": "import nothing_like_this\n"}), "python-unit")
        self.assertEqual(r["state"], "failed")
        self.assertIn("nothing_like_this", r["tests"][0]["output"])

    def test_only_the_modules_that_name_a_changed_one(self):
        root = repo({"thing.py": "", "tests/test_thing.py": "import unittest, sys\nsys.path.insert(0, '.')\nimport thing\nclass T(unittest.TestCase):\n    def test_t(self): pass\n",
                     "tests/test_x.py": "import unittest\nclass X(unittest.TestCase):\n    def test_x(self): pass\n"})
        self.assertEqual(list(go(root, "python-unit", related=["thing.py"])["by"]), ["test_thing.T.test_t"])


@needs("go")
class Go(unittest.TestCase):
    FILES = {"go.mod": "module example.com/x\n\ngo 1.21\n", "a/a.go": "package a\n\nfunc One() int { return 1 }\n",
             "b/b.go": "package b\n\nimport \"example.com/x/a\"\n\nfunc Two() int { return a.One() * 2 }\n",
             "b/b_test.go": 'package b\n\nimport "testing"\n\nfunc TestTwo(t *testing.T) {\n\tif Two() != 2 {\n\t\tt.Fatal("no")\n\t}\n}\n',
             "c/c_test.go": 'package c\n\nimport "testing"\n\nfunc TestC(t *testing.T) {\n\tt.Run("inner", func(t *testing.T) { t.Errorf("wrong: %d", 3) })\n}\n'}

    def test_a_subtest_is_the_failure_not_its_parent(self):
        r = go(repo(self.FILES), "go-unit")
        failed = [t for t in r["tests"] if t["verdict"] == "failed"]
        self.assertEqual([t["id"] for t in failed], ["example.com/x/c::TestC/inner"])
        self.assertEqual((failed[0]["file"], failed[0]["line"], failed[0]["message"], failed[0]["attempts"]), ("c/c_test.go", 6, "wrong: 3", 2))

    def test_code_that_does_not_build_is_one_failure(self):
        r = go(repo({**self.FILES, "a/a.go": "package a\n\nfunc One() int { return x }\n"}), "go-unit")
        self.assertEqual((r["state"], r["tests"][0]["name"]), ("failed", "the code does not build"))
        self.assertIn("undefined: x", r["tests"][0]["output"])

    def test_a_panic_is_a_failure_with_its_words(self):
        r = go(repo({**self.FILES, "c/c_test.go": 'package c\n\nimport "testing"\n\nfunc TestC(t *testing.T) { panic("oh no") }\n'}), "go-unit")
        self.assertEqual([t["message"] for t in r["tests"] if t["verdict"] == "failed"], ["panic: oh no"])
        self.assertIn("goroutine", next(t["output"] for t in r["tests"] if t["verdict"] == "failed"))

    def test_what_go_itself_says_of_a_test_is_its_message(self):
        race = 'package c\n\nimport "testing"\n\nfunc TestC(t *testing.T) {\n\tn, done := 0, make(chan bool)\n\tgo func() { n++; done <- true }()\n\tn++\n\t<-done\n}\n'
        r = go(repo({**self.FILES, "c/c_test.go": race}), "go-unit")
        self.assertEqual([t["message"] for t in r["tests"] if t["verdict"] == "failed"], ["race detected during execution of test"])

    def test_time_that_ran_out_is_not_code_that_does_not_build(self):
        slow = 'package c\n\nimport (\n\t"testing"\n\t"time"\n)\n\nfunc TestFirst(t *testing.T) {}\n\nfunc TestSlow(t *testing.T) { time.Sleep(time.Hour) }\n'
        r = go(repo({**self.FILES, "c/c_test.go": slow}), "go-unit", limit=40)
        self.assertEqual([(t["name"], t["verdict"], t["message"]) for t in r["tests"] if t["verdict"] != "passed"],
                         [("the module's tests", "timed-out", "ran out of time in TestSlow")])

    def test_the_same_where_a_runner_writes_its_report_at_the_end(self):
        r = go(repo({"tests/test_slow.py": "import time, unittest\n\n\nclass Slow(unittest.TestCase):\n    def test_it(self):\n        time.sleep(3600)\n"}), "python-unit", limit=3)
        self.assertEqual([(t["name"], t["verdict"], t["message"]) for t in r["tests"]], [("the suite", "timed-out", "ran out of time")])

    def test_the_packages_that_depend_on_a_changed_one(self):
        self.assertEqual(list(go(repo(self.FILES), "go-unit", related=["a/a.go"])["by"]), ["example.com/x/b::TestTwo"])

    def test_the_checks_all_run_and_name_the_line(self):
        r = go(repo({**self.FILES, "a/a.go": "package a\nfunc One() int { return 1 }\n", "c/c_test.go": 'package c\n\nimport (\n\t"fmt"\n\t"testing"\n)\n\nfunc TestC(t *testing.T) { fmt.Printf("%d", "x") }\n'}), "go-lint")
        self.assertEqual({t["name"]: t["verdict"] for t in r["tests"]}, {"gofmt": "failed", "go vet": "failed", "go.mod is tidy": "passed"})
        self.assertEqual(r["by"]["go vet"]["line"], 8)


@unittest.skipUnless(shutil.which("cargo-nextest"), "needs cargo-nextest")
class Rust(unittest.TestCase):
    FILES = {"Cargo.toml": '[package]\nname = "x"\nversion = "0.1.0"\nedition = "2021"\n',
             "src/lib.rs": "/// ```\n/// assert_eq!(x::two(), 2);\n/// ```\npub fn two() -> i32 { 2 }\n#[cfg(test)]\nmod t {\n    #[test]\n    fn inside() {}\n}\n",
             "tests/it.rs": "#[test]\nfn good() {}\n#[test]\nfn bad() {\n    assert_eq!(x::two(), 3, \"two is two\");\n}\n"}

    def test_names_places_and_the_documentation(self):
        r = go(repo(self.FILES), "rust-unit")
        self.assertEqual({k: t["verdict"] for k, t in r["by"].items()},
                         {"x::t::inside": "passed", "x::it::good": "passed", "x::it::bad": "failed", "doc tests": "passed"})
        bad = r["by"]["x::it::bad"]
        self.assertEqual((bad["file"], bad["line"], bad["attempts"]), ("tests/it.rs", 5, 2))
        self.assertIn("two is two", bad["message"])

    def test_code_that_does_not_build(self):
        r = go(repo({**self.FILES, "src/lib.rs": "pub fn two() -> i32 { nope }\n"}), "rust-unit")
        self.assertEqual((r["state"], r["tests"][0]["name"]), ("failed", "the code does not build"))
        self.assertIn("nope", r["tests"][0]["output"])


class Builtin(unittest.TestCase):
    def found(self, name, files):
        return [(f.file, f.line) for f in builtin.HYGIENE[name](repo(files))]

    def test_links(self):
        name = "links lead somewhere"
        self.assertEqual(self.found(name, {"a.md": "# The `x_y` part\n[ok](#the-x_y-part) [ok](b/c.md#two-1) [ok](https://x) `[no](gone)`\n[bad](gone.md)\n[bad](b/c.md#three)\n",
                                           "b/c.md": "## Two\n## Two\n```\n# not a heading\n[x](gone)\n```\n"}), [("a.md", 3), ("a.md", 4)])

    def test_a_rust_test_file_nobody_declares(self):
        found = builtin.undeclared(repo({"tests/suite/main.rs": "mod a;\n#[path = \"b.rs\"]\nmod other;\n", "tests/suite/a.rs": "mod d;", "tests/suite/b.rs": "", "tests/suite/c.rs": "", "tests/suite/d.rs": ""}))
        self.assertEqual([f.file for f in found], ["tests/suite/c.rs"])

    def test_a_guide_that_is_split_is_cited_as_one(self):
        files = {"ARCHITECTURE.md": "# A\n## Limits\n", "docs/architecture/sync.md": "# Sync\n**Order.** x\n## Retries\n",  # hygiene: allow (made up)
                 "a.rs": "// ARCHITECTURE.md § Sync (Order)\n// ARCHITECTURE.md § Retries\n// ARCHITECTURE.md § Limits\n// ARCHITECTURE.md § Nowhere\n"}  # hygiene: allow (made up)
        self.assertEqual(self.found("cited sections are there", files), [("a.rs", 4)])

    def test_cited_sections(self):
        guide = "# X\n## The parts\n**A lead-in** (`x`). Words.\n### 2.1 Speed, as measured\n- **Another**: y\n"
        code = ("// ARCHITECTURE.md § The parts (A lead-in): ok\n// ARCHITECTURE.md § Speed.\n// (ARCHITECTURE.md § 2.1) ok\n"  # hygiene: allow (made up)
                "// ARCHITECTURE.md § Another\n// ARCHITECTURE.md § Gone, and more\n// ARCHITECTURE.md § The parts (Nothing)\n// tests/README.md § Else\n")  # hygiene: allow (made up)
        self.assertEqual(self.found("cited sections are there", {"ARCHITECTURE.md": guide, "README.md": "# R\n", "a.rs": code}), [("a.rs", 5), ("a.rs", 6)])

    def test_actions(self):
        self.assertEqual(self.found("Actions are pinned by commit", {".github/workflows/a.yml": f"steps:\n  - uses: x/y@v1\n  - uses: x/y@{'a' * 40} # v1\n  - uses: ./local\n"}),
                         [(".github/workflows/a.yml", 2)])

    def test_leftovers_and_conflicts(self):
        self.assertEqual(self.found("no leftovers and no large files", {"a.orig": "", "b": ""}), [("a.orig", None)])
        self.assertEqual(self.found("no merge conflict committed", {"a": "x\n<<<<<<< HEAD\n1\n=======\n2\n>>>>>>> b\n", "b.md": "=======\n"}), [("a", 2)])

    def test_forbidden_words_and_a_private_list_that_is_never_printed(self):
        files = {"tests/ci.toml": 'version = 2\n[hygiene]\nforbid = ["FIX(ME)"]\nallow = ["ok/*"]\n', "a": "x FIXME\n", "ok/b": "FIXME"}  # hygiene: allow (a test of the rule)
        self.assertEqual(self.found("no forbidden words", files), [("a", 1)])
        os.environ["STANDARDS_FORBID"] = "secret-host\n"
        try:
            got = builtin.forbidden(repo({"a": "at Secret-Host\n"}))
        finally:
            del os.environ["STANDARDS_FORBID"]
        self.assertEqual(len(got), 1)
        self.assertNotIn("host", got[0].message.lower())

    def test_the_private_words_may_say_whose_project_it_is(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        for name, text in {"README.md": "[x](https://github.com/alexhome/tool)\ncurl https://get.alexhome.io/tool/install.sh\nsee alexhome/other\nssh alexhome.lan\n",
                           "LICENSE": "Copyright alexhome\n", "src/a.rs": "use alexhome::x;\n", "alexhome.txt": "x\n"}.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text)
        subprocess.run("git init -q && git add -A && git remote add origin https://github.com/alexhome/tool.git", shell=True, cwd=root, check=True)
        with mock.patch.dict(os.environ, {"STANDARDS_FORBID": "AlexHome"}):
            found = builtin.private(root)
        self.assertEqual([(f.file, f.line) for f in found], [("README.md", 4), ("alexhome.txt", None)])
        self.assertFalse(any("alexhome" in f.message.lower() for f in found))

    def test_a_test_file_nobody_runs(self):
        self.assertEqual([f.file for f in builtin.sync(repo({"src/a.spec.ts": "", "tests/fixtures/b.test.ts": ""}))], ["src/a.spec.ts"])
        self.assertEqual(builtin.sync(repo({"package.json": '{"devDependencies": {"vitest": "5"}}', "src/a.spec.ts": ""})), [])

    def test_a_script_that_nobody_can_run(self):
        root = repo({"tests/ci.toml": 'version = 2\n[suite.phone]\nrun = "tests/phone.sh --all"\nnightly = "only"\n', "tests/phone.sh": "#!/bin/sh\n"})
        found = builtin.sync(root)
        self.assertEqual([f.file for f in found], ["tests/phone.sh"])
        self.assertIn("git update-index --chmod=+x tests/phone.sh", found[0].message)
        (root / "tests/phone.sh").chmod(0o755)
        self.assertEqual(builtin.sync(root), [])

    def test_a_failure_says_what_it_was_and_not_only_that_it_differed(self):
        said = javascript.said
        self.assertEqual(said("Error: expect(received).toBe(expected) // Object.is equality\n\nExpected: 3\nReceived: 2\n\n  10 | x\n"),
                         "Error: expect(received).toBe(expected) // Object.is equality\nExpected: 3\nReceived: 2")
        self.assertEqual(said("Error: expect(received).toEqual(expected)\n\n- Expected  - 1\n+ Received  + 1\n\n  Array [\n-   \"a\",\n+   \"b\",\n  ]\n"),
                         'Error: expect(received).toEqual(expected)\nExpected: "a"\nReceived: "b"')
        self.assertEqual(said("Test timeout of 60000ms exceeded.\n\nError: locator.click: Test timeout of 60000ms exceeded.\nCall log:\n  - waiting for getByRole('button')\n"),
                         "Test timeout of 60000ms exceeded.\nError: locator.click: Test timeout of 60000ms exceeded.\nwaiting for getByRole('button')")
        self.assertEqual(said("Error: boom\n    at a.ts:3\n"), "Error: boom")
        self.assertEqual(said(""), "")


class Places(unittest.TestCase):
    """The line a tool's output names, for the tools whose reports are only text."""

    def test_each_tool(self):
        root = repo({"a": ""})
        ctx = checks.Context(root=root, dir=root, out=root, suite=None)
        for text, want in [
            ("error[E0425]: cannot find value `nope`\n --> src/lib.rs:1:23\n", ("src/lib.rs", 1, "error[E0425]: cannot find value `nope`")),
            ("src/a.ts(9,22): error TS2339: Property 'x' does not exist.\n", ("src/a.ts", 9, "error TS2339: Property 'x' does not exist.")),
            (f"\n{root}/src/b.js\n  3:7  error  'x' is never used  no-unused-vars\n", ("src/b.js", 3, "'x' is never used no-unused-vars")),
            ("Checking formatting...\n[warn] src/c.ts\n[warn] Code style issues found\n", ("src/c.ts", None, "is not formatted")),
            ("Diff in src/lib.rs:12:\n-x\n", ("src/lib.rs", 12, "is not formatted")),
            ("something odd\nError: it broke\nbye\n", (None, None, "Error: it broke")),
        ]:
            with self.subTest(text=text[:30]):
                self.assertEqual(checks.where(ctx, text), want)


class Images(unittest.TestCase):
    def test_what_an_answer_has_wrong(self):
        self.assertEqual(image.expect({"status": 200, "says": "ok", "headers": {"Cache-Control": "no-store"}, "json": {"a": 1}}, 200, {"cache-control": "no-store"}, '{"a": 1, "s": "ok"}'), [])
        wrong = image.expect({"body": "ok", "not-says": "x", "headers": {"A": "b"}}, 503, {}, "x")
        self.assertEqual(len(wrong), 4)
        self.assertIn("answered 503, not 200", wrong[0])


class Owners(unittest.TestCase):
    """Who a failure belongs to (spec § 7.1)."""

    def test_a_provider_that_fails_is_standards_and_an_unknown_runner_too(self):
        root = repo({"tests/s.yml": "services: {x: {image: 'example.invalid/none:1'}}\n", "tests/ci.toml": 'version = 2\n[suite.python-unit]\nservices = "tests/s.yml"\n',
                     "tests/test_a.py": "import unittest\nclass A(unittest.TestCase):\n    def test_a(self): pass\n"})
        old, job.providers.TRIES = job.providers.TRIES, 1
        try:
            suite = discover.suites(root, config.load(root))["python-unit"]
            original = job.providers.Bench.step
            job.providers.Bench.step = lambda self, name, work, tries=1, pause=0: original(self, name, work, 1, 0)
            r = job.run(root, {"id": "u"}, suite, Path(tempfile.mkdtemp()), install=False)
        finally:
            job.providers.Bench.step, job.providers.TRIES = original, old
        self.assertEqual((job.state(r), r["tests"]), ("broken", []))
        self.assertTrue(all(s["owner"] == "standards" for s in r["steps"]))
        self.assertEqual(job.state(job.run(root, {"id": "v"}, config.Suite(name="v", runner="nothing"), Path(tempfile.mkdtemp()), install=False)), "broken")

    @needs("npm")
    def test_a_lockfile_that_does_not_match_is_the_repositorys(self):
        root = repo({"package.json": '{"name":"x","version":"1.0.0","scripts":{"test":"node --test"},"dependencies":{"left-pad":"1.3.0"}}',
                     "package-lock.json": '{"name":"x","version":"1.0.0","lockfileVersion":3,"packages":{"":{"name":"x","version":"1.0.0"}}}', "tests/a.test.mjs": ""})
        r = job.run(root, {"id": "u"}, discover.suites(root, config.load(root))["js-unit"], Path(tempfile.mkdtemp()), install=True)
        self.assertEqual(job.state(r), "failed")
        self.assertEqual((r["tests"][0]["name"], r["tests"][0]["command"]), ("the lockfile does not match package.json", "npm install"))


class History(unittest.TestCase):
    def run_of(self, verdict, day, attempts=1):
        return {"ended": f"2026-12-{day:02d}T00:00:00Z", "jobs": [{"suite": "u", "tests": [{"id": "a", "verdict": verdict, "seconds": 2, "attempts": attempts}]}]}

    def test_the_owner_puts_a_test_in_quarantine_and_lets_one_out(self):
        h = history.load(None)
        for _ in range(2):
            history.update(h, self.run_of("flaky", 1))
        said = history.hold('{"add": ["u::b"], "release": ["u::a"]}')
        self.assertEqual(history.quarantined(h, [], said), {"u::b"})
        self.assertEqual(history.quarantined(h, ["u::b"], said), set())  # a test the repository says must always decide
        self.assertEqual(history.held(h, {"u::b"}), [{"test": "u::b", "since": "", "clean": 0, "needs": 20}])
        for text in (None, "", "not json", "[]", '{"add": 1}'):
            self.assertEqual(history.hold(text), {"add": [], "release": [], "at": {}}, text)
        for text in ('{"at": 1}', '{"at": {"u::a": "soon"}}', '{"at": {"u::a": "2026-12-01"}}'):
            self.assertEqual(history.hold(text)["at"], {}, text)

    def test_a_test_that_was_let_out_begins_anew_and_can_come_back(self):
        h = history.load(None)
        for day in (1, 2):
            history.update(h, self.run_of("flaky", day, 2))
        said = history.hold('{"release": ["u::a"], "at": {"u::a": "2026-12-03T00:00:00Z"}}')
        self.assertEqual(history.quarantined(h), {"u::a"})
        self.assertEqual(history.quarantined(h, [], said), set(), "at once, before any run has said so")
        history.update(h, self.run_of("flaky", 4, 2), said)
        self.assertEqual(history.quarantined(h, [], said), set(), "one flake since: the two before it do not count")
        history.update(h, self.run_of("flaky", 5, 2), said)
        self.assertEqual(history.quarantined(h, [], said), {"u::a"}, "two since: it is not steady")

    def test_two_flakes_in_two_weeks_quarantine_and_twenty_clean_runs_release(self):
        h = history.load(None)
        history.update(h, self.run_of("flaky", 1, 2))
        self.assertEqual(history.quarantined(h), set())
        history.update(h, self.run_of("flaky", 10, 2))
        self.assertEqual(history.quarantined(h), {"u::a"})
        self.assertEqual(history.quarantined(h, ["u::a"]), set())
        for _ in range(19):
            history.update(h, self.run_of("quarantined", 11))
        self.assertEqual(history.quarantined(h), {"u::a"})
        history.update(h, self.run_of("quarantined", 11))
        self.assertEqual(history.quarantined(h), set())

    def test_flakes_far_apart_do_not_quarantine(self):
        h = history.load(None)
        for day in (1, 17):
            history.update(h, self.run_of("flaky", day, 2))
        self.assertEqual(history.quarantined(h), set())


    def test_flakes_of_the_merged_pull_request_count_once(self):
        h = history.load(None)
        said = {"run": "7", "ended": "2026-12-03T00:00:00Z", "passed": [], "flaky": ["u::a", "bench::p99"]}
        for _ in range(2):  # a run that is started again reads the same pull request
            history.update(h, self.run_of("passed", 3), None, said, {"bench"})
        self.assertEqual(len(h["tests"]["u::a"]["flakes"]), 1)
        self.assertNotIn("bench::p99", h["tests"])
        history.update(h, self.run_of("passed", 4), None, {**said, "run": "8", "ended": "2026-12-04T00:00:00Z"})
        self.assertIn("u::a", history.quarantined(h))

    def test_one_flake_there_and_one_on_main_are_two(self):
        h = history.load(None)
        history.update(h, self.run_of("flaky", 3, 2), None, {"run": "7", "ended": "2026-12-03T00:00:00Z", "flaky": ["u::a"]})
        self.assertEqual(history.quarantined(h), {"u::a"})

    def test_a_flake_from_before_a_test_was_let_out_does_not_count(self):
        h = history.load(None)
        out = history.hold('{"release": ["u::a"], "at": {"u::a": "2026-12-03T00:00:00Z"}}')
        history.update(h, self.run_of("flaky", 4, 2), out, {"run": "7", "ended": "2026-12-02T00:00:00Z", "flaky": ["u::a"]})
        self.assertEqual(history.quarantined(h, [], out), set())

    def test_a_budget_is_never_quarantined(self):
        h = history.load(None)
        for day in (1, 2, 3):
            history.update(h, self.run_of("flaky", day, 2), measured={"u"})
        self.assertEqual(history.quarantined(h), set())


class Merged(unittest.TestCase):
    """What the pull request of a commit of main said, from a GitHub that answers from a table."""

    RECORD = {"mode": "pr", "run_id": "5", "ended": "2026-12-03T00:00:00Z", "tree": "t1", "jobs": [{"suite": "u", "tests": [
        {"id": "a", "verdict": "passed"}, {"id": "b", "verdict": "flaky"}, {"id": "c", "verdict": "failed"}, {"name": "no id", "verdict": "passed"}]}]}

    def ask(self, here="t1", pulls=None, record=None):
        run = {"id": 5, "path": ".github/workflows/ci.yml", "event": "pull_request", "conclusion": "success", "name": "CI", "display_title": "x"}
        pulls = [{"merged_at": "x", "merge_commit_sha": "sha", "head": {"sha": "head"}}] if pulls is None else pulls
        with mock.patch.object(github, "get", side_effect=lambda path, **q: pulls if path.endswith("/pulls") else {"workflow_runs": [{**run, "id": 6, "conclusion": "cancelled"}, run]}), \
                mock.patch.object(github, "every", return_value=[{"name": "standards-record", "id": 1, "expired": False}]), \
                mock.patch.object(github, "artifact", return_value={"record.json": json.dumps(record or self.RECORD).encode()}):
            return merged.ask("o/r", "sha", here)

    def test_what_passed_with_the_same_content(self):
        self.assertEqual(self.ask(), {"run": "5", "ended": "2026-12-03T00:00:00Z", "passed": ["u::a", "u::b"], "flaky": ["u::b"], "jobs": []})

    def test_with_other_content_only_its_flakes_count(self):
        for got in (self.ask("t2"), self.ask(""), self.ask("t1", record={k: v for k, v in self.RECORD.items() if k != "tree"})):
            self.assertEqual((got["passed"], got["flaky"]), ([], ["u::b"]))

    @staticmethod
    def did(ident, verdict="passed", ok=True, **more):
        return {"id": ident, "suite": ident.split("-")[0], "tier": 1, "runner_seconds": 50, "queue_seconds": 9, "runner": ident, "tests": [{"id": "t", "name": "t", "seconds": 40, "verdict": verdict, "attempts": 1}],
                "steps": [{"name": "s", "owner": "standards", "seconds": 1, "ok": ok}], **more}

    def left(self, planned, did):
        """Of these jobs of main, those that still run, and the records of the others."""
        jobs = [{"id": i, "suite": i.split("-")[0], "runner": r} for i, r in planned]
        run, kept = merged.reuse(jobs, {"run": "5", "jobs": did})
        return [j["id"] for j in run], kept

    def test_a_suite_that_passed_with_this_content_is_not_run_again(self):
        run, kept = self.left([("a", "go"), ("b", "go"), ("c-1of2", "go"), ("c-2of2", "go"), ("image", "image"), ("image-arm64", "image")],
                              [self.did("a"), self.did("c-1of3"), self.did("c-2of3", tests=[]), self.did("c-3of3"), self.did("image")])
        self.assertEqual(run, ["b", "image-arm64"])
        self.assertEqual([r["id"] for r in kept], ["a", "c-1of3", "c-2of3", "c-3of3", "image"])
        self.assertEqual((kept[0]["reused"], kept[0]["took"], kept[0]["runner_seconds"], kept[0]["queue_seconds"]), ("5", 50, 0, 0))
        self.assertNotIn("runner", kept[0])

    def test_what_did_not_wholly_pass_runs(self):
        for did in ([self.did("a", "failed")], [self.did("a", "timed-out")], [self.did("a", ok=False)], [self.did("a", tests=[])], [self.did("a-1of2")], [self.did("a-1of2"), self.did("a-2of2", "failed")]):
            self.assertEqual(self.left([("a", "go")], did), (["a"], []))

    def test_what_reads_the_change_and_an_app_run_on_main_too(self):
        planned = [("a", "hygiene"), ("b", "secrets"), ("c", "sync"), ("d", "cmake-lint"), ("e", "iphone-build")]
        self.assertEqual(self.left(planned, [self.did(i) for i, _ in planned])[0], ["a", "b", "c", "d", "e"])

    def test_only_a_green_run_is_taken_over(self):
        jobs = [self.did("a")]
        for outcome, n in (("passed", 1), ("failed", 0), ("pending", 0)):
            self.assertEqual(len(self.ask(record={**self.RECORD, "jobs": jobs, "outcome": outcome})["jobs"]), n)
        self.assertEqual(self.ask("t2", record={**self.RECORD, "jobs": jobs, "outcome": "passed"})["jobs"], [])

    def test_the_history_learns_from_what_was_taken_over_and_counts_a_flake_once(self):
        _, kept = self.left([("a", "go")], [self.did("a", "flaky")])
        run = {"ended": "2026-12-03T00:00:00Z", "jobs": kept}
        data = history.update({"version": 1, "tests": {}}, run, merged={"run": "5", "ended": run["ended"], "flaky": ["a::t"]})
        self.assertEqual((len(data["tests"]["a::t"]["flakes"]), data["tests"]["a::t"]["s"], data["suites"]["a"]["s"]), (1, [40], [50]))

    def test_the_plan_of_main_leaves_them_out_and_the_report_has_them(self):
        root, d = repo({"tests/test_a.py": "import unittest\nclass A(unittest.TestCase):\n    def test_a(self): pass\n"}), Path(tempfile.mkdtemp())
        did = [self.did("python-unittest", suite="python-unittest")]

        def plan(**more):
            p = {"run": "5", "ended": "2026-12-03T00:00:00Z", "passed": [], "flaky": [], "jobs": [dict(x) for x in did]}
            with mock.patch.object(merged, "ask", return_value=p), mock.patch.object(standards, "_releasing", return_value=[]), mock.patch.object(standards.release, "wanted", return_value=more.get("release")), \
                    mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/r", "GITHUB_OUTPUT": str(d / "out"), "GITHUB_STEP_SUMMARY": ""}), contextlib.redirect_stdout(io.StringIO()):
                standards.main(["--root", str(root), "plan", "--mode", "main", "--out", str(d / "plan.json")])
            return json.loads((d / "plan.json").read_text())
        name = next(j["id"] for j in plan()["jobs"] + plan().get("reused", []) if "python" in j["id"])
        did[0].update(id=name, suite=name)
        p = plan()
        self.assertNotIn(name, [j["id"] for j in p["jobs"]])
        self.assertIn("hygiene", [j["id"] for j in p["jobs"]])
        run = report.assemble(p, [self.did(j["id"], suite=j["suite"]) for j in p["jobs"]] + p["reused"], {"run_id": "9", "commit": "abcdef0", "repository": "o/r", "ref": "", "started": "x", "ended": "y"})
        self.assertEqual((run["outcome"], name in [j["id"] for j in run["jobs"]], record.validate(run)), ("passed", True, []))
        self.assertIn("1 suite passed on the pull request", report.comment(run))
        released = plan(release={"tag": "v1.0.0", "last": "", "version": "1.0.0"})
        self.assertEqual((name in [j["id"] for j in released["jobs"]], [r["id"] for r in released["reused"]]), (False, [name]), "a merge that is released")

    def test_a_release_takes_over_what_passed_with_its_content(self):
        """The run on main first, which has what the pull request did; else the pull request's."""
        main = {"mode": "main", "run_id": 8, "tree": "t1", "outcome": "passed", "jobs": [self.did("a")]}
        pull = {**self.RECORD, "outcome": "passed", "jobs": [self.did("b")]}

        def ask(here="t1", **kept):
            runs = {"push": [{"id": 8, "path": ".github/workflows/ci.yml", "event": "push", "conclusion": "success"}], "pull_request": [{"id": 5, "path": ".github/workflows/ci.yml", "event": "pull_request", "conclusion": "success"}]}
            got = {8: main, 5: pull, **kept.get("records", {})}
            with mock.patch.object(github, "get", side_effect=lambda path, **q: [{"merged_at": "x", "merge_commit_sha": "sha", "head": {"sha": "h"}}] if path.endswith("/pulls") else {"workflow_runs": runs[q["event"]]}), \
                    mock.patch.object(github, "every", side_effect=lambda path, key=None, **q: [{"name": "standards-record", "id": int(path.split("/")[-2]), "expired": False}] if got[int(path.split("/")[-2])] else []), \
                    mock.patch.object(github, "artifact", side_effect=lambda repo, i: {"record.json": json.dumps(got[i]).encode()}), contextlib.redirect_stdout(io.StringIO()):
                found = merged.released("o/r", "sha", here)
            return found and (found["run"], [j["id"] for j in found["jobs"]])
        self.assertEqual(ask(), ("8", ["a"]))
        for no in (None, {**main, "outcome": "failed"}, {**main, "tree": "t0"}, {**main, "mode": "nightly"}):
            self.assertEqual(ask(records={8: no}), ("5", ["b"]), no)
        self.assertIsNone(ask("t2"), "another content")
        self.assertIsNone(ask(""), "a content that is not known")
        self.assertIsNone(ask(records={8: None, 5: {**pull, "outcome": "failed"}}))

    def test_a_release_runs_its_other_systems_and_what_reads_the_change(self):
        run, kept = self.left([("whole-ubuntu", "scenario"), ("whole-fedora", "scenario"), ("secrets", "secrets")], [self.did("whole-ubuntu"), self.did("secrets")])
        self.assertEqual((run, [r["id"] for r in kept]), (["whole-fedora", "secrets"], ["whole-ubuntu"]))

    def test_nothing_is_said_without_a_pull_request_or_an_answer(self):
        self.assertIsNone(self.ask(pulls=[]))
        self.assertIsNone(self.ask(pulls=[{"merged_at": "x", "merge_commit_sha": "other", "head": {"sha": "h"}}]))
        with mock.patch.object(github, "get", side_effect=github.Error(403, "no")), contextlib.redirect_stdout(io.StringIO()):
            self.assertIsNone(merged.ask("o/r", "sha", "t1"))


class SecondMachine(unittest.TestCase):
    """`standards job`, `again` and `report` one after another, as the workflow calls them."""

    PASSES = "    def test_a(self): pass\n"
    FAILS = "    def test_a(self): self.fail('no')\n"

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def call(self, *argv):
        out = self.d / "output"
        out.write_text("")
        with mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(out), "GITHUB_REPOSITORY": "", "GITHUB_STEP_SUMMARY": ""}), contextlib.redirect_stdout(io.StringIO()) as said:
            code = standards.main(["--root", str(self.root), *argv])
        return code, dict(x.split("=", 1) for x in out.read_text().splitlines()), said.getvalue()

    def goes(self, then, passed=("python-unittest::*",), quarantined=(), more=""):
        """A test that fails on the first machine and does `then` on the second: how each step ends."""
        head = "import unittest\nclass A(unittest.TestCase):\n"
        self.root = repo({"tests/test_a.py": head + self.FAILS + more})
        plan, first, all_ = self.d / "plan.json", self.d / "one", self.d / "results"
        self.call("plan", "--mode", "main", "--out", str(plan))
        p = json.loads(plan.read_text())
        j = next(j for j in p["jobs"] if j["runner"] == "unittest")
        p["jobs"], ident = [j], f"{j['suite']}::test_a.A.test_a"
        p["merged"] = {"run": "5", "ended": "2026-12-03T00:00:00Z", "passed": [ident] if passed else [], "flaky": []}
        p["quarantined"] = [ident] if quarantined else []
        plan.write_text(json.dumps(p))
        code, out, said = self.call("job", j["id"], "--plan", str(plan), "--out", str(first))
        shutil.copytree(first, all_ / f"standards-job-{j['id']}")
        _, again, _ = self.call("again", "--plan", str(plan), "--results", str(all_))
        jobs = json.loads(again["jobs"])
        if jobs and then:
            (self.root / "tests/test_a.py").write_text(head + then + more)
            self.second = self.call("job", j["id"], "--plan", str(plan), "--out", str(self.d / "two"), "--again", jobs[0]["again"])[0]
            shutil.copytree(self.d / "two", all_ / f"standards-job-{jobs[0]['id']}")
        gate = self.call("report", "--plan", str(plan), "--results", str(all_), "--out", str(self.d / "report"), "--history", str(self.d / "none"), "--new-history", str(self.d / "history"))[0]
        return code, out.get("again"), jobs, gate, said

    def test_what_passed_on_the_pull_request_is_tried_on_a_new_machine_and_is_flaky(self):
        code, again, jobs, gate, said = self.goes(self.PASSES)
        self.assertEqual((code, again, len(jobs), self.second, gate), (0, "true", 1, 0, 0))
        self.assertTrue(jobs[0]["id"].startswith("again-"))
        self.assertNotIn("::error", said)
        test = json.loads((self.d / "report/record.json").read_text())["jobs"][0]["tests"][0]
        self.assertEqual((test["verdict"], test["attempts"]), ("flaky", 3))
        self.assertEqual(len(next(iter(json.loads((self.d / "history").read_text())["tests"].values()))["flakes"]), 1)

    def test_what_fails_there_too_is_red(self):
        code, again, _, gate, _ = self.goes(self.FAILS)
        self.assertEqual((code, again, self.second, gate), (0, "true", 1, 1))

    def test_a_new_machine_that_never_answers_clears_nothing(self):
        self.assertEqual(self.goes(None)[3], 1)

    def test_a_failure_the_pull_request_did_not_disprove_is_red_at_once(self):
        code, again, jobs, gate, said = self.goes(self.PASSES, passed=())
        self.assertEqual((code, again, jobs, gate), (1, None, [], 1))
        self.assertIn("::error", said)

    def test_next_to_a_certain_failure_nothing_is_tried_again(self):
        code, _, jobs, gate, _ = self.goes(self.PASSES, more="    def test_b(self): self.fail('new')\n")
        self.assertEqual((code, jobs, gate), (1, [], 1))

    def test_a_quarantined_test_does_not_make_its_job_red(self):
        code, again, jobs, _, said = self.goes(self.PASSES, passed=(), quarantined=(1,))
        self.assertEqual((code, again, jobs), (0, None, []))
        self.assertNotIn("::error", said)

    def test_a_budget_is_measured_on_a_new_machine_on_a_pull_request_too(self):
        r = {"suite": "b", "tests": [{"id": "p99", "verdict": "failed"}, {"id": "p50", "verdict": "passed"}, {"id": "", "verdict": "failed"}]}
        self.assertEqual(job.doubt(r, "bench", set()), ["p99"])
        self.assertEqual(job.doubt(r, "command", set()), [])
        self.assertEqual(job.state({**r, "tests": r["tests"][:2], "steps": [], "doubt": ["p99"]}), "doubt")


class Coverage(unittest.TestCase):
    """Which lines of a change no test runs, from the real runners."""

    def measure(self, suite, files, changed):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for name, text in files.items():
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text(textwrap.dedent(text))
            record = job.run(root, {"id": suite.name, "tier": 1}, suite, root / "out", install=False, changed={f: set(n) for f, n in changed.items()})
        self.assertEqual(job.state(record), "passed", record)
        return record.get("changed_lines")

    @unittest.skipUnless(sys.version_info >= (3, 12), "sys.monitoring came with Python 3.12")
    def test_python_counts_a_script_a_test_starts(self):
        got = self.measure(config.Suite("u", runner="unittest"), {
            "lib.py": "def used():\n    return 1\n\ndef unused():\n    return 2\n",
            "tool.py": "import sys\nif len(sys.argv) > 1:\n    print('no test does this')\nprint('ran')\n",
            "tests/test_a.py": """\
                import subprocess, sys, unittest
                from pathlib import Path
                ROOT = Path(__file__).resolve().parent.parent
                sys.path.insert(0, str(ROOT))
                import lib
                class A(unittest.TestCase):
                    def test_a(self):
                        self.assertEqual(lib.used(), 1)
                        subprocess.run([sys.executable, str(ROOT / "tool.py")], check=True)
                """}, {"lib.py": range(1, 6), "tool.py": range(1, 5), "tests/test_a.py": range(1, 9)})
        self.assertEqual(got, {"lib.py": {"ran": [1, 2, 4], "not": [5]}, "tool.py": {"ran": [1, 2, 4], "not": [3]}})

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_node_leaves_blank_lines_and_comments_out(self):
        got = self.measure(config.Suite("n", runner="node-test"), {
            "lib.mjs": "export function used() {\n  return 1;\n}\n\n// about unused\nexport function unused() {\n  return 2;\n}\n",
            "tests/a.test.mjs": "import test from 'node:test';\nimport assert from 'node:assert';\nimport { used } from '../lib.mjs';\ntest('a', () => assert.equal(used(), 1));\n"},
            {"lib.mjs": range(1, 9)})
        self.assertEqual(got, {"lib.mjs": {"ran": [1, 2, 6], "not": [7]}})

    @unittest.skipUnless(shutil.which("go"), "go is not installed")
    def test_go_counts_what_another_packages_test_runs(self):
        version = ".".join(subprocess.run(["go", "env", "GOVERSION"], capture_output=True, text=True).stdout.strip().removeprefix("go").split(".")[:2])
        got = self.measure(config.Suite("g", runner="go"), {
            "go.mod": f"module example.com/m\n\ngo {version}\n",
            "lib/lib.go": "package lib\n\nfunc Used() int {\n\treturn 1\n}\n\nfunc Unused() int {\n\treturn 2\n}\n",
            "tests/lib_test.go": "package tests\n\nimport (\n\t\"testing\"\n\n\t\"example.com/m/lib\"\n)\n\nfunc TestUsed(t *testing.T) {\n\tif lib.Used() != 1 {\n\t\tt.Fatal()\n\t}\n}\n"},
            {"lib/lib.go": range(1, 10)})
        self.assertEqual(got, {"lib/lib.go": {"ran": [3, 4], "not": [7, 8]}})

    def test_a_line_that_ran_in_any_job_ran_and_the_comment_says_the_rest(self):
        found = coverage.merge([{"a.go": {"ran": [1], "not": [2, 3, 4, 9]}}, {"a.go": {"ran": [2], "not": [1, 3, 4, 9]}}])
        self.assertEqual(found, {"a.go": {"ran": [1, 2], "not": [3, 4, 9]}})
        self.assertEqual(coverage.say(found), "**3 of the 5 lines this change adds are run by no test:**\n\n- `a.go`: 3-4, 9")
        self.assertEqual(coverage.say({"a.go": {"ran": [1], "not": []}}), "Every line this change adds is run by a test (1).")
        self.assertEqual(coverage.say({}), "")

    def test_tests_fixtures_and_configuration_are_not_code_to_cover(self):
        self.assertEqual([f for f in ("src/a.ts", "tests/a.ts", "a_test.go", "a.go", "vite.config.ts", "x/test_a.py", "docs/a.md", "src/a.test.ts", "crates/x/src/lib.rs") if coverage.counts(f)],
                         ["src/a.ts", "a.go", "crates/x/src/lib.rs"])


class Builds(unittest.TestCase):
    """[build.<name>] with a suite that needs it."""

    def run_with(self, script, files=()):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            (root / "tests/ci.toml").write_text(f"version = 2\n[build.tool]\nscript = {json.dumps(script)}\nfiles = {json.dumps(list(files))}\n[suite.python-unit]\nneeds = \"build:tool\"\n")
            (root / "tests/test_a.py").write_text("import unittest\nfrom pathlib import Path\nclass A(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(Path('made').read_text(), 'x')\n")
            suite = discover.suites(root, config.load(root))["python-unit"]
            return job.run(root, {"id": "python-unit", "tier": 1}, suite, root / "out", install=False)

    def test_it_is_built_before_the_tests(self):
        self.assertEqual(job.state(self.run_with("printf x > made", ["made"])), "passed")

    def test_one_that_fails_is_the_repositorys(self):
        for script, files, said in (("echo boom; exit 3", [], "tool does not build"), ("true", ["made"], "did not make made")):
            with self.subTest(script=script):
                r = self.run_with(script, files)
                self.assertEqual(job.state(r), "failed")
                self.assertIn(said, r["tests"][0]["message"])


@unittest.skipUnless(shutil.which("cmake") and shutil.which("clang++"), "needs CMake and clang")
class CMake(unittest.TestCase):
    """A CMake project of a few lines, built and tested by the real tools."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.out = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.out)
        self.write("CMakeLists.txt", """cmake_minimum_required(VERSION 3.21)
project(x CXX)
enable_testing()
add_executable(sums sums.cpp)
add_test(NAME Sums.Add COMMAND sums add)
add_test(NAME Sums.Order COMMAND sums order)
add_test(NAME Wire.Talks COMMAND sums add)
set_tests_properties(Sums.Add Sums.Order PROPERTIES LABELS unit)
set_tests_properties(Wire.Talks PROPERTIES LABELS integration)
if(FUZZ)
  add_executable(fuzz_text fuzz.cpp)
endif()
""")
        self.write("CMakePresets.json", json.dumps({"version": 6, "configurePresets": [
            {"name": "base", "hidden": True, "generator": "Unix Makefiles", "binaryDir": "${sourceDir}/build/${presetName}", "cacheVariables": {"CMAKE_CXX_COMPILER": "clang++", "CMAKE_EXPORT_COMPILE_COMMANDS": "ON"}},
            {"name": "dev", "inherits": "base"}, {"name": "fuzz", "inherits": "base", "cacheVariables": {"FUZZ": "ON"}}],
            "buildPresets": [{"name": "dev", "configurePreset": "dev"}, {"name": "fuzz", "configurePreset": "fuzz"}],
            "testPresets": [{"name": "dev", "configurePreset": "dev", "output": {"outputOnFailure": True}}]}))
        self.write("sums.cpp", """#include <cstdio>
#include <cstring>
int main(int, char** argv) {
  if (std::strcmp(argv[1], "order") == 0) {
    std::puts("/x/sums.cpp:7: Failure\\nthe order was lost");
    return 1;
  }
  return 0;
}
""".replace("/x/", f"{self.root}/"))
        # Answers as libFuzzer does (its runtime is not on every machine): the input that broke it, and what broke.
        self.write("fuzz.cpp", """#include <cstdio>
#include <cstring>
#include <string>
int main(int n, char** argv) {
  for (int i = 1; i < n; ++i)
    if (std::strncmp(argv[i], "-artifact_prefix=", 17) == 0) {
      std::FILE* f = std::fopen((std::string(argv[i] + 17) + "crash-1").c_str(), "w");
      std::fputs("x!", f);
      std::fclose(f);
    }
  std::puts("==7== ERROR: libFuzzer: deadly signal");
  return 77;
}
""")
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)

    def write(self, name, text):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def ctx(self, toml="", name="cmake-unit", **kw):
        suite = discover.suites(self.root, config.parse("version = 2\n" + toml))[name]
        return adapters.Context(root=self.root, dir=self.root, out=self.out, suite=suite, limit=120, **kw)

    def test_every_test_with_what_it_said(self):
        got = {t.id: t for t in cmake.ctest(self.ctx()).tests}
        self.assertEqual({k: t.verdict for k, t in got.items()}, {"Sums.Add": "passed", "Sums.Order": "failed", "Wire.Talks": "passed"})
        bad = got["Sums.Order"]
        self.assertEqual((bad.file, bad.line, bad.message), ("sums.cpp", 7, "the order was lost"))
        self.assertEqual(bad.command, "ctest --preset dev -R '^Sums\\.Order$'")

    def test_labels_and_one_test(self):
        ctx = self.ctx('[suite.integration]\nrunner = "ctest"\ntests = "integration"\n', "integration")
        self.assertEqual([t.id for t in cmake.ctest(ctx).tests], ["Wire.Talks"])
        self.assertEqual([t.id for t in cmake.ctest(ctx, ["Sums.Add"]).tests], ["Sums.Add"])

    def test_code_that_does_not_compile(self):
        self.write("sums.cpp", "int main() { return nothing; }\n")
        got = cmake.ctest(self.ctx())
        self.assertIn("nothing", got.broken)
        self.assertIn("cmake --build --preset dev", got.broken_command)

    def test_a_fuzz_target_and_the_input_that_breaks_it(self):
        self.write("tests/fuzz/corpus/text/one", "abc")
        ctx = self.ctx('[suite.fuzz]\nrunner = "fuzz"\n', "fuzz")
        with mock.patch.object(cmake, "FUZZ_S", 10):
            got = cmake.fuzz(ctx)
        self.assertEqual([(t.id, t.verdict) for t in got.tests], [("text", "failed")], got.broken)
        self.assertIn("deadly signal", got.tests[0].message)
        self.assertIn("b'x!'", got.tests[0].message)

    def test_only_changed_files_get_clang_tidy(self):
        self.write(".clang-tidy", "Checks: '-*,readability-braces-around-statements'\nWarningsAsErrors: '*'\n")
        self.write(".clang-format", "BasedOnStyle: Google\n")
        names = lambda ctx: [c.name for c in checks.checks(ctx)]
        self.assertEqual(names(self.ctx(name="cmake-lint")), ["clang-format"])
        self.assertEqual(names(self.ctx(name="cmake-lint", files=["README.md"])), ["clang-format"])
        self.assertEqual(names(self.ctx(name="cmake-lint", files=["sums.cpp"])), ["clang-format", "clang-tidy"])
        self.assertEqual(names(self.ctx(name="cmake-lint", whole=True)), ["clang-format", "clang-tidy"])


class Containers(unittest.TestCase):
    def test_what_runs_in_the_repositorys_own_image(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        for name, text in {"CMakeLists.txt": "", "Dockerfile": "", "toolchain.ref": "ghcr.io/alex/tools:1\n", "web/package.json": '{"scripts": {"lint": "x"}}', "web/package-lock.json": "{}"}.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text)
        cfg = config.parse('version = 2\ncontainer = "toolchain.ref"\n[build.tool]\nscript = "make tool"\n[suite.fix]\nrunner = "pytest"\n[suite.deploy]\nrun = "tests/deploy.sh"\ncontainer = false\nneeds = "build:tool"\n', root)
        got = {n: s.container for n, s in discover.suites(root, cfg).items()}
        self.assertEqual({n for n, c in got.items() if c == "ghcr.io/alex/tools:1"}, {"cmake-lint", "cmake-unit", "fix"})
        self.assertFalse(got["deploy"])
        self.assertEqual(discover.suites(root, cfg)["deploy"].builds_in, "ghcr.io/alex/tools:1")

    def test_a_command_runs_there_with_the_checkout_at_its_own_path(self):
        ctx = adapters.Context(root=Path("/work"), dir=Path("/work/sub"), out=Path("/out"), suite=config.Suite("x"), env={"PATH": "/bin", "A": "1"}, container="tools:1")
        with mock.patch.object(shell, "run", return_value=shell.Done(0, "", 0.0)) as run:
            ctx.shell("make all")
        argv = " ".join(run.call_args.args[0])
        for part in ("-v /work:/work", "-v /out:/out", "-w /work/sub", "-e A=1", "tools:1 bash -o pipefail -c make all"):
            self.assertIn(part, argv)
        self.assertNotIn("PATH=", argv)


@unittest.skipUnless(shutil.which("go"), "needs Go")
class GoMore(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        for name, text in {"go.mod": "module example.com/x\n\ngo 1.24\n", "a/a.go": "package a\n\nfunc Bad(s string) bool { return len(s) > 0 && s[0] == 'x' }\n",
                           "a/a_test.go": "package a\n\nimport \"testing\"\n\nfunc FuzzBad(f *testing.F) {\n\tf.Add(\"y\")\n\tf.Fuzz(func(t *testing.T, s string) {\n\t\tif Bad(s) {\n\t\t\tt.Fatal(\"x is bad\")\n\t\t}\n\t})\n}\n",
                           "slow/slow_test.go": "//go:build slow\n\npackage slow\n\nimport \"testing\"\n\nfunc TestSlow(t *testing.T) {}\n"}.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text)
        subprocess.run("git init -q && git add -A", shell=True, cwd=self.root, check=True)

    def run_(self, toml, name, whole=False):
        suite = discover.suites(self.root, config.parse("version = 2\n" + toml))[name]
        ctx = adapters.Context(root=self.root, dir=self.root, out=Path(tempfile.mkdtemp()), suite=suite, limit=120, whole=whole, env={"GOTOOLCHAIN": "local", "GOFLAGS": "-mod=mod"})
        self.addCleanup(shutil.rmtree, ctx.out)
        return adapters.get(suite.runner)(ctx)

    def test_a_fuzz_target_gives_the_input_that_broke_it(self):
        with mock.patch("standards_ci.adapters.gotest.FUZZ_S", 12):
            t = self.run_('[suite.fuzz]\nrunner = "go-fuzz"\n', "fuzz").tests[0]
        self.assertEqual((t.id, t.verdict, t.file), ("FuzzBad", "failed", "a/a_test.go"))
        self.assertIn('string("x', t.message)

    def test_packages_behind_a_tag(self):
        self.assertEqual([t.name for t in self.run_('[suite.slow]\nrunner = "go"\ntests = ["-tags=slow", "./slow"]\n', "slow").tests], ["example.com/x/slow TestSlow"])


class WhatRunsWhen(unittest.TestCase):
    def test_nights_and_systems(self):
        cfg = config.parse('version = 2\n[suite.a]\nrun = "x {system}"\nnightly = { systems = ["debian-13", "fedora"] }\n[suite.b]\nrun = "y"\nnightly = "only"\n[suite.c]\nrun = "z"\nnightly = true\n[suite.d]\nrun = "x {system}"\nnightly = { systems = ["a", "b"], first = "main" }\n')
        s = cfg.suites
        self.assertEqual([planner.systems(s["a"], m) for m in ("pr", "main", "nightly", "release")], [["debian-13"], ["debian-13"], ["debian-13", "fedora"], ["debian-13", "fedora"]])
        self.assertEqual([[planner.runs_in(s[n], m) for m in ("pr", "main", "nightly", "release")] for n in "bcd"], [[False, False, True, True], [False, True, True, True], [False, True, True, True]])

    def test_a_command_whose_time_is_over_says_that_and_not_its_last_words(self):
        r = job.run(Path(tempfile.mkdtemp()), {"id": "a", "suite": "a"}, config.Suite("a", run="echo it goes well; sleep 60", runner="command"), Path(tempfile.mkdtemp()), install=False, limit=1)
        self.assertEqual([(t["verdict"], t["message"], t["output"].strip()) for t in r["tests"]], [("timed-out", "ran out of time", "it goes well")])

    def test_a_command_is_told_its_system(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        r = job.run(root, {"id": "a-fedora", "suite": "a", "system": "fedora"}, config.Suite("a", run="echo on {system}; false", runner="command"), Path(tempfile.mkdtemp()), install=False)
        self.assertIn("on fedora", r["tests"][0]["output"])


class NamedServices(unittest.TestCase):
    def test_a_service_by_its_name(self):
        out = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, out)
        ctx = adapters.Context(root=out, dir=out, out=out, suite=config.Suite("x", services=["postgres:16", "redis"]))
        file, = providers.composed(ctx)
        said = json.loads(Path(file).read_text())["services"]
        port = ctx.env["POSTGRES_PORT"]
        self.assertEqual((said["postgres"]["image"], said["postgres"]["ports"]), ("postgres:16", [f"127.0.0.1:{port}:5432"]))
        self.assertEqual(ctx.env["DATABASE_URL"], f"postgres://test:test@127.0.0.1:{port}/test")
        self.assertEqual(ctx.env["REDIS_URL"], f"redis://127.0.0.1:{ctx.env['REDIS_PORT']}")
        self.assertEqual(providers.composed(ctx), [file])
        self.assertEqual(ctx.env["POSTGRES_PORT"], port, "asked again, it is where it was")
        self.assertEqual(tuple(providers.NAMED), config.KNOWN_SERVICES)

    @unittest.skipUnless(DOCKER, "needs Docker and images from the internet: CI runs it")
    def test_every_one_of_them_starts_and_answers(self):
        out = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, out)
        for name in providers.NAMED:
            with self.subTest(name):
                ctx = adapters.Context(root=out, dir=out, out=out, suite=config.Suite("x", services=[name]))
                bench = providers.Bench()
                try:
                    providers.services(ctx, bench)
                    with socket.create_connection(("127.0.0.1", int(ctx.env[f"{name.upper()}_PORT"])), 5):
                        pass
                finally:
                    bench.close()


class ServicesOfAProgram(unittest.TestCase):
    def test_up_env_down(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        script = root / "tests/services.sh"
        script.parent.mkdir()
        script.write_text("#!/bin/sh\necho $1 >> log\n[ $1 != up ] || { [ -f again ] || { touch again; exit 1; }; }\n[ $1 != env ] || printf 'export A=1\\nexport URL=\"http://x:1/?a=b\"\\n'\n")
        script.chmod(0o755)
        ctx = adapters.Context(root=root, dir=root, out=root, suite=config.Suite("x", services=["tests/services.sh"]))
        bench = providers.Bench()
        with mock.patch.object(shutil, "which", return_value="/bin/docker"), mock.patch.object(providers.time, "sleep"):
            providers.services(ctx, bench)
            bench.close()
        self.assertEqual((root / "log").read_text().split(), ["up", "down", "up", "env", "down"])  # the first `up` failed: from nothing again
        self.assertEqual((ctx.env["A"], ctx.env["URL"]), ("1", "http://x:1/?a=b"))


class ImageBuilds(unittest.TestCase):
    """Whose a build that failed is, with a docker that says what each folder's does."""

    def built(self, here: list[bool], base: bool, pull=True) -> tuple[str, dict]:
        root = repo({"Dockerfile": "FROM x\n"})
        first = git(root, "rev-parse", "HEAD").strip()
        (root / "Dockerfile").write_text("FROM y\n")
        git(root, "commit", "-qam", "second")
        tools = Path(tempfile.mkdtemp())
        (tools / "answers").write_text("\n".join("ok" if x else "no" for x in here) + "\n")
        (tools / "docker").write_text(f"""#!/bin/sh
[ "$1" = build ] || exit 0
if grep -q 'FROM x' Dockerfile; then [ {'ok' if base else 'no'} = ok ]; exit; fi
a=$(head -n1 {tools}/answers); sed -i 1d {tools}/answers
[ "$a" = ok ] || {{ echo '#9 1.2 Error: https://models.example.com/m answered 503'; exit 1; }}
""")
        (tools / "docker").chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": f"{tools}:{os.environ['PATH']}", "STANDARDS_BASE": first if pull else ""}), mock.patch.object(image, "PAUSE", 0), \
                mock.patch.object(image, "_started", lambda *a: None):
            r = job.run(root, {"id": "image", "tier": 2}, config.Suite("image", runner="image"), Path(tempfile.mkdtemp()), install=False)
        self.assertEqual(git(root, "worktree", "list").strip().count("\n"), 0)
        return job.state(r), r

    def test_a_download_that_comes_at_the_second_try_is_nothing(self):
        r = self.built([False, True], base=False)[1]  # (this docker builds and does nothing else)
        self.assertNotIn("build", " ".join([t["name"] for t in r["tests"]] + [s["name"] for s in r["steps"]]))

    def test_when_the_commit_before_does_not_build_either_nobody_is_blamed(self):
        state, r = self.built([False, False], base=False)
        self.assertEqual((state, r["tests"]), ("broken", []))
        self.assertIn("nor the one it starts from builds now", r["steps"][-1]["name"])
        self.assertEqual(self.built([False, False], base=False, pull=False)[0], "broken")

    def test_a_dockerfile_the_change_broke_is_the_changes(self):
        state, r = self.built([False, False], base=True)
        self.assertEqual((state, r["tests"][0]["message"]), ("failed", "Error: https://models.example.com/m answered 503"))


class FirstError(unittest.TestCase):
    def test_what_stopped_a_build(self):
        for text, want in [
            ("   Compiling a v1\nerror[E0425]: cannot find value `nope`\n --> src/lib.rs:3:5\nerror: could not compile `a`\n", ("src/lib.rs", 3, "cannot find value `nope`")),
            ("error: package `x v2` cannot be built because it requires rustc 1.90\n", (None, None, "package `x v2` cannot be built because it requires rustc 1.90")),
            ("# a/b\n./x.go:7:2: undefined: y\n", ("./x.go", 7, "undefined: y")),
            ("src/a.cpp:12:9: error: no member\n", ("src/a.cpp", 12, "error: no member")),
            ("#12 3.9 npm ERR! 404 Not Found\nERROR: failed to solve: process \"x\" did not complete\n", (None, None, "npm ERR! 404 Not Found")),
            ("ERROR: failed to solve: node:99: not found\n", (None, None, "failed to solve: node:99: not found")),
            ("nothing we know\n", (None, None, None))]:
            self.assertEqual(job.first_error(text), want)


class Workspaces(unittest.TestCase):
    def test_a_project_a_workspace_names_from_beside_it(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        for name, text in {"web/pnpm-workspace.yaml": 'packages:\n  - ui\n  - ../tests/web\n', "tests/web/package.json": "{}", "tests/other/package.json": "{}"}.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text)
        at = lambda d: providers.workspace(adapters.Context(root=root, dir=root / d, out=root, suite=config.Suite("x")))
        self.assertEqual((at("tests/web"), at("tests/other")), (root / "web", None))


class TestsOfAFolder(unittest.TestCase):
    def test_a_project_whose_tests_are_the_repositorys(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        for name, text in {"web/package.json": '{"devDependencies": {"vitest": "5"}, "scripts": {"test": "vitest run"}}', "web/pnpm-lock.yaml": "", "tests/web/a.test.ts": ""}.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text)
        subprocess.run("git init -q && git add -A", shell=True, cwd=root, check=True)
        self.assertEqual([f.file for f in builtin.sync(root)], ["tests/web/a.test.ts"])
        (root / "web/vitest.config.ts").write_text("export default { root: '..', test: { include: ['tests/web/**'] } };")
        self.assertEqual(builtin.sync(root), [])
        suite = discover.suites(root, config.load(root))["js-unit-web"]
        self.assertTrue(planner.touched(suite, ["tests/web/a.test.ts"], {".", "web"}))
        self.assertFalse(planner.touched(suite, ["engine/x.cpp"], {".", "web"}))


class Help(unittest.TestCase):
    def test_it_lists_what_a_person_types_and_nothing_else(self):
        """argparse prints its own word for "say nothing" beside a command that has it as its help."""
        for words, listed, hidden in ([], "check", "on-machine"), (["iphone"], "setup", "pictures"):
            text = subprocess.run([sys.executable, str(Path(__file__).resolve().parent.parent / "ci/standards.py"), *words, "--help"], capture_output=True, text=True, check=True).stdout
            self.assertIn(f"    {listed} ", text)
            self.assertNotIn(f"    {hidden}", text)
            self.assertNotIn("SUPPRESS", text)


class Advisories(unittest.TestCase):
    def test_a_finding_names_its_crate_and_what_helps(self):
        said = """error[vulnerability]: Deserializing RawValue from Map skips JSON validation
   ┌─ /work/Cargo.lock:75:1
   │
75 │ serde_json 1.0.154 registry+https://github.com/rust-lang/crates.io-index
   │ ------------- security vulnerability detected
   ├ Solution: Upgrade to >=1.0.156 (try `cargo update -p serde_json`)

advisories FAILED
"""
        self.assertEqual(checks.advisories(said), "Deserializing RawValue from Map skips JSON validation (serde_json 1.0.154). Upgrade to >=1.0.156 (try `cargo update -p serde_json`)")
        self.assertEqual(checks.advisories("error: something else"), "")


class Ports(unittest.TestCase):
    def test_the_port_an_image_serves_on(self):
        for exposed, check, port in ((["2019/tcp", "443/tcp", "443/udp", "80/tcp"], None, 80), (["3000/tcp"], None, 3000), ([], None, None), (["9000/tcp", "9100/tcp"], None, 9000),
                                     (["80/tcp", "9100/tcp"], ["CMD-SHELL", "wget -qO- http://127.0.0.1:9100/health"], 9100), (["80/tcp"], ["CMD", "curl", "http://localhost/health"], 80)):
            with self.subTest(exposed=exposed, check=check):
                self.assertEqual(image.web_port({"ExposedPorts": dict.fromkeys(exposed, {}), "Healthcheck": {"Test": check} if check else None}), port)




@unittest.skipUnless(DOCKER, "needs Docker and an image from the internet: CI runs it")
class Image(unittest.TestCase):
    """The image adapter against real containers: a web server of a few lines, with a second target."""

    DOCKERFILE = """\
        FROM mirror.gcr.io/library/busybox:1.37 AS small
        RUN mkdir /www /data && echo hello > /www/index.html && echo '<a href="/a-1.js">' > /www/page && echo js > /www/a-1.js
        ENV GREETING=nobody
        EXPOSE 8080
        VOLUME /data
        CMD ["sh", "-c", "echo $GREETING > /www/who; date +%s%N >> /data/starts; exec httpd -f -p 8080 -h /www"]
        FROM small AS large
        USER 1000
        CMD ["sh", "-c", "exec httpd -f -p 8080 -h /www"]
        """

    def outcome(self, toml):
        root = repo({"Dockerfile": textwrap.dedent(self.DOCKERFILE), "tests/image.toml": textwrap.dedent(toml)})
        record = job.run(root, {"id": "image", "tier": 2}, config.Suite("image", runner="image"), Path(tempfile.mkdtemp()), install=False)
        return {t["name"]: (t["verdict"], t.get("message")) for t in record["tests"]}, record

    def test_each_kind_of_check_against_both_targets(self):
        got, record = self.outcome("""\
            targets = ["small", "large"]
            health = "/index.html"
            [[check]]
            name = "says hello"
            path = "/index.html"
            body = "hello"
            [[check]]
            name = "the page's script"
            path = "/page"
            follow = '/a-\\d\\.js'
            body = "js"
            [[check]]
            name = "started with a name"
            target = "small"
            path = "/who"
            env = { GREETING = "you" }
            body = "you"
            [[check]]
            name = "remembers its first start"
            target = "small"
            restart = true
            exec = "sh -c 'wc -l < /data/starts'"
            body = "2"
            [[check]]
            name = "runs alone, without a network"
            run = "sh -c 'echo $GREETING; exit 3'"
            network = "none"
            says = "nobody"
            exit = 3
            [[check]]
            name = "is not there"
            path = "/none"
            status = 404
            """)
        self.assertEqual({n: m for n, (v, m) in got.items() if v != "passed"}, {}, record)
        self.assertEqual(len(got), 15)

    def test_what_is_wrong_is_said_and_only_that_runs_again(self):
        got, record = self.outcome("""\
            health = "/index.html"
            [config]
            user = "node"
            [[check]]
            name = "says goodbye"
            path = "/index.html"
            body = "goodbye"
            """)
        self.assertEqual(got["says goodbye"], ("failed", "said 'hello', not 'goodbye'"))
        self.assertEqual(got["the image's user"], ("failed", "is '1000', not 'node'"))
        self.assertEqual(got["the image starts with nothing configured"][0], "passed")

    def test_a_dockerfile_that_does_not_build_is_the_repositorys(self):
        root = repo({"Dockerfile": "FROM mirror.gcr.io/library/busybox:1.37\nRUN exit 4\n"})
        record = job.run(root, {"id": "image", "tier": 2}, config.Suite("image", runner="image"), Path(tempfile.mkdtemp()), install=False)
        self.assertEqual(job.state(record), "failed")


class Unfinished(unittest.TestCase):
    """What every repository is held to, and the rules one adds."""

    def test_what_is_not_finished_and_what_a_line_says_about_itself(self):
        root = repo({"a.rs": "fn a() { dbg!(1); }\n// about todo lists\n#[ignore]\n#[ignore = \"needs a server\"]\n",
                     "a.py": "x = 1  # " + "TO" + "DO: later\ny = 2  # " + "FIX" + "ME hygiene: allow (its name)\n", "docs/a.md": "TO" + "DO\n",
                     "tests/a.test.ts": "it.only('x', f)\n", "tests/fixtures/b.rs": "dbg!(1)\n"})
        self.assertEqual({(f.file, f.line) for f in builtin.unfinished(root)}, {("a.rs", 1), ("a.rs", 3), ("a.py", 1), ("tests/a.test.ts", 1)})

    def test_a_repositorys_own_words_say_where_and_why(self):
        root = repo({"tests/ci.toml": """\
            version = 2
            [[hygiene.forbid]]
            match = '\\b[Mm]ilestone\\b'
            why = "how it was built is not said"
            in = "docs/*"
            not-in = "docs/plan.md"
            unless = "Bay"
            """, "docs/a.md": "A milestone\nMilestone Bay\n", "docs/plan.md": "milestone\n", "README.md": "milestone\n"})
        config.load(root)
        self.assertEqual([(f.file, f.line, f.message) for f in builtin.forbidden(root)], [("docs/a.md", 1, "how it was built is not said")])

    def test_a_mistake_in_one_is_said(self):
        root = repo({"tests/ci.toml": "version = 2\n[hygiene]\nforbid = ['(', { match = 'x' }]\n"})
        with self.assertRaises(config.ConfigError) as e:
            config.load(root)
        self.assertEqual(len(e.exception.problems), 2)


class Bench(unittest.TestCase):
    """A budget against real commits: `speed` holds what the program 'measures', times the machine."""

    def measure(self, base, head, machine="1", budgets="[[budget]]\nname = 'p99'\nmax = 100\n[[budget]]\nname = 'rate'\nmin = 50\n", pull=True, then=None, night=False):
        root = repo({"speed": base, "budgets.toml": budgets, "bench.py": """\
            import os, pathlib
            p99, rate = map(float, pathlib.Path("speed").read_text().split())
            slow = float(os.environ["MACHINE"])
            print(f"warming up\\np99 {p99 * slow} ns\\nrate    {int(rate / slow):,} ops/s")
            """})
        first = git(root, "rev-parse", "HEAD").strip()
        (root / "speed").write_text(head)
        git(root, "commit", "-qam", "second", "--allow-empty")
        if then:
            (root / "other").write_text(then)
            git(root, "add", "-A")
            git(root, "commit", "-qm", "third")
        suite = config.Suite("speed", runner="bench", run="python3 bench.py", budgets="budgets.toml")
        with mock.patch.dict(os.environ, {"MACHINE": machine, "STANDARDS_BASE": first if pull else ""}):
            r = job.run(root, {"id": "speed", "tier": 2}, suite, Path(tempfile.mkdtemp()), install=False, base=first if night else None)
        self.assertEqual(git(root, "worktree", "list").strip().count("\n"), 0)
        return {t["name"].split(":")[0]: (t["verdict"], t.get("message")) for t in r["tests"]}

    def test_within_budget(self):
        self.assertEqual(self.measure("90 60", "95 55"), {"p99": ("passed", None), "rate": ("passed", None)})

    def test_a_slow_machine_is_not_the_changes_fault(self):
        self.assertEqual(self.measure("90 60", "91 60", machine="3")["p99"], ("passed", "273 ns, over its budget, and so is the base commit with 270: this machine cannot tell"))

    def test_a_change_that_is_worse_than_its_base_and_over_fails(self):
        got = self.measure("90 60", "150 40")
        self.assertEqual(got["p99"], ("failed", "150 ns, over its budget; the base commit has 90 on the same machine"))
        self.assertEqual(got["rate"][0], "failed")

    def test_outside_a_pull_request_the_commit_before_is_the_base(self):
        self.assertEqual(self.measure("150 60", "151 60", pull=False)["p99"][0], "passed")
        self.assertIn("the base commit has 90", self.measure("90 60", "150 60", pull=False)["p99"][1])

    def test_a_night_finds_what_an_earlier_merge_of_the_day_made_slower(self):
        self.assertEqual(self.measure("90 60", "150 60", pull=False, then="x")["p99"][0], "passed")
        self.assertIn("the base commit has 90", self.measure("90 60", "150 60", pull=False, then="x", night=True)["p99"][1])

    def test_a_program_is_not_measured_against_itself(self):
        """Where only the workflow differs, as when standards tries a new version: once is enough to know."""
        root = repo({"speed": "150", "budgets.toml": "p99_ms = 100\nsize_mb = 10\n", ".github/workflows/ci.yml": "a",
                     "bench.py": "open('times', 'a').write('x')\nprint('p99_ms', open('speed').read())\nprint('size_mb 30')\n"})
        (root / ".github/workflows/ci.yml").write_text("b")
        git(root, "commit", "-qam", "second")
        with mock.patch.dict(os.environ, {"STANDARDS_BASE": ""}):
            r = job.run(root, {"id": "speed", "tier": 2}, config.Suite("speed", runner="bench", run="python3 bench.py", budgets="budgets.toml"), Path(tempfile.mkdtemp()), install=False)
        self.assertEqual([(t["verdict"], t["message"]) for t in r["tests"]], [("passed", f"{n}, over its budget, and the commit before has the same program: this change did not do it") for n in (150, 30)])
        self.assertEqual((root / "times").read_text(), "x")

    def test_a_program_the_base_does_not_have_yet_measures_both(self):
        root = repo({"speed": "90", "budgets.toml": "p99_ms = 100\n"})
        first = git(root, "rev-parse", "HEAD").strip()
        (root / "speed").write_text("150")
        (root / "tests").mkdir()
        (root / "tests/bench.py").write_text("print('p99_ms', open('speed').read())\n")
        git(root, "add", "-A")
        git(root, "commit", "-qm", "second")
        with mock.patch.dict(os.environ, {"STANDARDS_BASE": first}):
            r = job.run(root, {"id": "speed", "tier": 2}, config.Suite("speed", runner="bench", run="python3 tests/bench.py", budgets="budgets.toml"), Path(tempfile.mkdtemp()), install=False)
        self.assertEqual(r["tests"][0]["message"], "150, over its budget; the base commit has 90 on the same machine")

    def measured(self, head: list[float], base: list[float]) -> tuple[str, int]:
        """The verdict on a budget of 100, and how often the change was measured, when the runs give these."""
        root = repo({"budgets.toml": "p99_ms = 100\n", "x": ""})
        ctx = mock.Mock(root=root, dir=root, out=root, base="b", suite=config.Suite("speed", runner="bench", run="measure", budgets="budgets.toml"), where=lambda: "")
        ctx.shell = lambda c, cwd=None: shell.Done(0, f"p99_ms {(head if cwd in (None, root) else base).pop(0)}", 0)
        n = len(head)
        with mock.patch.object(bench, "_base", lambda _: root / "base"), mock.patch.object(bench.changes, "git"):
            return bench.run(ctx).tests[0].verdict, n - len(head)

    def test_a_number_that_comes_and_goes_is_measured_until_it_is_clear(self):
        self.assertEqual(self.measured([140, 150, 130], [99, 96]), ("failed", 3))
        self.assertEqual(self.measured([140, 150, 130, 135, 128, 125], [96, 180, 98, 97, 99]), ("passed", 6), "the base is as bad now and then")
        self.assertEqual(self.measured([140, 150, 130, 105], [97, 180, 98]), ("passed", 4), "not worse after all")

    def test_a_machine_that_cannot_hold_the_budget_only_tells_what_is_twice_as_bad(self):
        self.assertEqual(self.measured([347, 350], [311]), ("passed", 2))
        self.assertEqual(self.measured([900, 950, 910], [311, 305]), ("failed", 3))

    def test_with_nothing_to_compare_time_never_fails_and_a_size_does(self):
        root = repo({"budgets.toml": "p99_ms = 100\nsize_mb = 10\n", "bench.py": "print('p99_ms 900\\nsize_mb 30')"})
        with mock.patch.dict(os.environ, {"STANDARDS_BASE": ""}):
            r = job.run(root, {"id": "speed", "tier": 2}, config.Suite("speed", runner="bench", run="python3 bench.py", budgets="budgets.toml"), Path(tempfile.mkdtemp()), install=False)
        self.assertEqual([t["verdict"] for t in r["tests"]], ["passed", "failed"])

    def test_a_budget_nothing_measures_fails(self):
        self.assertIn("measured nothing named size", self.measure("1 60", "1 60", budgets="size = 3\np99 = 5\n")["size"][1])


@needs("shellcheck", "actionlint")
class Commands(unittest.TestCase):
    """How a command of a job is run (shell.run)."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def left(self, name: str) -> bool:
        pid = int((self.dir / name).read_text())
        try:
            return "Z" not in Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        except OSError:
            return False

    def test_what_left_the_group_does_not_hold_a_command_past_its_limit(self):
        """Playwright starts a server in a session of its own; it held the output of a job for 40 minutes."""
        began = time.monotonic()
        done = shell.run("setsid sh -c 'echo $$ > server; exec sleep 60' & while [ ! -s server ]; do sleep 0.05; done; echo up; sleep 60", cwd=self.dir, limit=1)
        self.assertTrue(done.timed_out)
        self.assertEqual(done.output, "up\n")
        self.assertLess(time.monotonic() - began, 20)
        self.assertFalse(self.left("server"))

    def test_what_a_command_leaves_running_is_not_waited_for_and_goes_on(self):
        with mock.patch.object(shell, "GRACE", 0.5):
            done = shell.run("setsid sh -c 'echo $$ > server; while :; do echo tick; sleep 0.1; done' & while [ ! -s server ]; do sleep 0.05; done; echo done", cwd=self.dir, limit=60)
        self.assertEqual((done.code, done.timed_out), (0, False))
        self.assertIn("done\n", done.output)
        self.assertLess(done.seconds, 10)
        self.assertTrue(self.left("server"))
        os.kill(int((self.dir / "server").read_text()), 9)

    def test_the_output_is_whole(self):
        done = shell.run("printf 'one\\r\\ntwo\\n\\303\\251\\nlast'; seq 200000 | tail -n 1", cwd=self.dir)
        self.assertEqual(done.output, "one\ntwo\n\u00e9\nlast200000\n")
        heard = []
        self.assertEqual(shell.run("echo a; echo b >&2; exit 3", cwd=self.dir, heard=heard.append).code, 3)
        self.assertEqual(heard, ["a\n", "b\n"])


class ShellScripts(unittest.TestCase):
    def test_a_repository_without_shell_scripts_has_nothing_wrong_with_them(self):
        self.assertEqual(go(repo({"README.md": "# a\n"}), "hygiene")["by"]["shell scripts"]["verdict"], "passed")

    def test_a_script_that_is_wrong_is_found(self):
        self.assertEqual(go(repo({"a.sh": "#!/bin/sh\nif [ $x == 1 ]; then\n"}), "hygiene")["by"]["shell scripts"]["verdict"], "failed")


class SecretScan(unittest.TestCase):
    def read(self, root: Path, whole: bool = False, **env) -> str:
        suite = config.Suite(name="secrets", runner="secrets", whole_history=whole)
        with mock.patch.dict(os.environ, {"STANDARDS_BASE": "", "STANDARDS_PUSHED": "", "GITHUB_EVENT_PATH": "", **env}):
            return checks.new_commits(mock.Mock(root=root, suite=suite))

    def test_a_finding_says_where_it_is_and_never_what(self):
        said = "Finding:     KEY=REDACTED\nSecret:      REDACTED\nRuleID:      jwt\nEntropy:     5.1\nFile:        dev/a.env\nLine:        3\nCommit:      f30c459021552ef38525f3f6bfc306d5372a19ac\nAuthor:      a\n\n9:29AM WRN leaks found: 1\n"
        file, line, message = checks.leaks(said)
        self.assertEqual((file, line, message.split("\n")[0]), ("dev/a.env", 3, "jwt in dev/a.env:3, commit f30c459"))
        self.assertIsNone(checks.leaks("fatal: bad revision\n"))

    def test_the_workflow_gives_the_scan_the_history_it_reads(self):
        """`x && 0 || 1` is always 1 in a workflow: 0 is false there."""
        for f in (Path(__file__).resolve().parents[1] / ".github/workflows").glob("*.yml"):
            self.assertNotRegex(f.read_text(), r"&& (0|false|'') \|\|", f.name)

    def test_a_change_is_scanned_by_its_own_commits_and_the_night_reads_everything(self):
        root = repo({"a": "1"})
        first = changes.git(root, "rev-parse", "HEAD").strip()
        (root / "a").write_text("2")
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.com", "commit", "-qam", "two"], cwd=root, check=True)
        self.assertEqual(self.read(root, STANDARDS_BASE=first), f" --log-opts={first}..HEAD")
        self.assertEqual(self.read(root, STANDARDS_PUSHED=first), f" --log-opts={first}..HEAD")
        self.assertEqual(self.read(root, STANDARDS_PUSHED="0" * 40), " --log-opts=HEAD", "a new branch")
        self.assertEqual(self.read(root, STANDARDS_PUSHED="1" * 40), " --log-opts=HEAD", "a history that was rewritten")
        self.assertEqual(self.read(root, whole=True, STANDARDS_PUSHED=first), "")

    def test_a_new_branch_is_scanned_from_where_it_left_main(self):
        """What is old news on main is no finding of the branch that a new version is tried on."""
        root = repo({"a": "1"})
        first = changes.git(root, "rev-parse", "HEAD").strip()
        subprocess.run(["git", "update-ref", "refs/remotes/origin/trunk", first], cwd=root, check=True)
        (root / "a").write_text("2")
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.com", "commit", "-qam", "two"], cwd=root, check=True)
        event = Path(tempfile.mkdtemp()) / "event.json"
        event.write_text(json.dumps({"repository": {"default_branch": "trunk"}}))
        said = {"STANDARDS_PUSHED": "0" * 40, "GITHUB_EVENT_PATH": str(event)}
        self.assertEqual(self.read(root, GITHUB_REF_NAME="try", **said), " --log-opts=origin/trunk..HEAD")
        self.assertEqual(self.read(root, GITHUB_REF_NAME="trunk", **said), " --log-opts=HEAD", "main itself")


class Runners(unittest.TestCase):
    """Which jobs share a runner, and what each runner is prepared with."""

    def test_a_machine_outlives_the_tests_and_their_second_try(self):
        self.assertEqual([runner.minutes(s) for s in (600, 5400, 20000)], [35, 195, 350])

    def test_a_machine_that_ran_out_of_time_is_tried_again(self):
        """GitHub says "cancelled" of a job that took longer than it may."""
        text = (Path(__file__).resolve().parents[1] / ".github/workflows/standards.yml").read_text()
        collect = text[text.index("\n  collect:"):text.index("\n  again:")]
        self.assertIn("needs.plan.outputs.jobs != '[]' && (needs.run.result != 'success' ||", collect)

    def test_what_follows_standards_own_run_asks_the_gate_and_not_github(self):
        """GitHub calls a run failed whose lost job passed on its second machine."""
        text = (Path(__file__).resolve().parents[1] / ".github/workflows/ci.yml").read_text()
        job_ = text[text.index("\n  canary:"):]
        self.assertIn("if: ${{ !cancelled() && needs.ci.outputs.passed == 'true' &&", job_[:job_.index("runs-on:")])

    @staticmethod
    def job(suite, runner_="node-test", tier=1, **more):
        return {"id": suite, "suite": suite, "runner": runner_, "dir": ".", "tier": tier, "runs_on": "ubuntu-24.04", "machines": False, "services": [], "shard": [1, 1], "limit_s": 300, **more}

    def packs(self, jobs, seconds=None):
        return [[j["id"] for j in p] for p in runner.together(jobs, seconds or {})]

    def test_before_anything_is_known_only_what_cannot_be_long_shares(self):
        jobs = [self.job("hygiene", "hygiene"), self.job("secrets", "secrets"), self.job("sync", "sync"), self.job("js-unit"), self.job("rust-lint", "rust-lint")]
        self.assertEqual(self.packs(jobs), [["sync", "hygiene", "secrets"], ["js-unit"], ["rust-lint"]])

    def test_a_suite_joins_once_it_has_shown_that_it_is_quick(self):
        jobs = [self.job("hygiene", "hygiene"), self.job("js-unit"), self.job("slow"), self.job("browser", tier=2), self.job("part", shard=[1, 2])]
        self.assertEqual(self.packs(jobs, {"js-unit": 4, "slow": 200, "browser": 3, "part": 9}), [["js-unit", "hygiene"], ["slow"], ["part"], ["browser"]])

    def test_short_suites_with_services_share_too_and_an_image_is_built_first(self):
        jobs = [self.job("db", "command", 2, services=["db.yml"]), self.job("image", "image", 2), self.job("bench", "bench", 2), self.job("phone", "command", 2, devices=["android"]),
                self.job("files", "command", 2, release=["deb"]), self.job("long", "command", 2), self.job("e2e", "playwright", 2, runs_on="other"), self.job("hygiene", "hygiene")]
        self.assertEqual(self.packs(jobs, {"db": 50, "image": 110, "bench": 9, "phone": 9, "files": 9, "long": 121, "e2e": 90}),
                         [["hygiene"], ["image", "db"], ["e2e"], ["bench"], ["phone"], ["files"], ["long"]])
        with tempfile.TemporaryDirectory() as d:
            m = runner.matrix(Path(d), jobs, {"db": 50, "image": 40})
        self.assertEqual([(x["id"], x["cache_of"], x["docker"]) for x in m if " " in x["jobs"]], [("short", "short", True)])

    def test_the_parts_of_a_suite_share_a_cache(self):
        parts = [self.job("e2e", "playwright", 2, id=f"e2e-{i}of2", shard=[i, 2]) for i in (1, 2)]
        with tempfile.TemporaryDirectory() as d:
            m = runner.matrix(Path(d), parts)
            again = runner.doubtful(Path(d), parts[:1], {"e2e-1of2": ["t"]})
        self.assertEqual([(x["id"], x["cache_of"]) for x in m + again], [("e2e-1of2", "e2e"), ("e2e-2of2", "e2e"), ("again-e2e-1of2", "e2e")])

    def test_a_full_runner_is_followed_by_another_and_systems_do_not_mix(self):
        jobs = [self.job(f"s{i}") for i in range(5)] + [self.job("mac", runs_on="xcode-27")]
        self.assertEqual(self.packs(jobs, {**{f"s{i}": 60 for i in range(5)}, "mac": 5}), [["s0", "s1"], ["s2", "s3"], ["s4"], ["mac"]])

    def test_a_shared_runner_has_what_each_of_its_jobs_needs(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "package.json").write_text("{}")
            (root / "go.mod").write_text("module x\n")
            m = runner.matrix(root, [self.job("js-unit"), self.job("go-unit", "go"), self.job("hygiene", "hygiene")], {"js-unit": 5, "go-unit": 6})
        self.assertEqual(len(m), 1)
        self.assertEqual((m[0]["id"], m[0]["jobs"], m[0]["node"], m[0]["go"]), ("quick", "js-unit go-unit hygiene", "package.json", "go.mod"))
        self.assertIn("~/go/pkg/mod", m[0]["cache_paths"])
        self.assertIn("~/.npm", m[0]["cache_paths"])

    def test_the_history_learns_what_a_suite_takes(self):
        data = {"version": 1, "tests": {}}
        for s in (10.0, 12.0):
            data = history.update(data, {"ended": "2026-12-01T00:00:00Z", "jobs": [{"suite": "a", "runner_seconds": s, "steps": [], "tests": [{"id": "x", "seconds": 4, "verdict": "passed"}]}]})
        fell = {"suite": "a", "runner_seconds": 1.0, "steps": [], "tests": [{"id": "x", "seconds": 0.1, "verdict": "failed"}]}
        data = history.update(data, {"ended": "2026-12-01T00:00:00Z", "jobs": [fell] * 5})  # (it ended before its time)
        self.assertEqual(history.seconds(data), {"a": 12.0})
        self.assertEqual(data["suites"]["a"]["fixed"][:2], [6.0, 8.0])

    def test_the_history_learns_how_long_a_whole_suite_keeps_machines_busy(self):
        def job_(ident, seconds, ok=True):
            return {"id": ident, "suite": "a", "runner_seconds": seconds, "steps": [{"seconds": 10, "ok": ok}], "tests": [{"id": "x", "seconds": 50, "verdict": "passed"}]}
        learn = lambda data, *jobs: history.update(data, {"ended": "2026-12-01T00:00:00Z", "jobs": list(jobs)})
        data = learn({"version": 1, "tests": {}}, job_("a-1of2", 60), job_("a-2of2", 70))
        self.assertEqual(history.works(data), {"a": 110})
        self.assertEqual(history.works(learn(data, job_("a-1of2", 60), job_("a-2of2", 5, ok=False))), {"a": 110})  # not all of it
        self.assertEqual(history.works(learn({"version": 1, "tests": {}}, job_("a-ubuntu", 60), job_("a-fedora", 90))), {"a": 80})


class Report(unittest.TestCase):
    PLAN = {"mode": "pr", "jobs": [{"id": "a", "suite": "a", "tier": 1}, {"id": "b", "suite": "b", "tier": 1}]}
    ABOUT = {"repository": "o/r", "run_id": "1", "commit": "abcdef0", "ref": "", "started": "2026-12-23T00:00:00Z", "ended": "2026-12-23T00:01:00Z"}

    def jobs(self, *tests, steps=()):
        return [{"id": "a", "suite": "a", "tier": 1, "runner_seconds": 1, "queue_seconds": 0, "tests": list(tests), "steps": list(steps)},
                {"id": "b", "suite": "b", "tier": 1, "runner_seconds": 1, "queue_seconds": 0, "tests": [], "steps": []}]

    def test_every_failure_with_its_command_is_in_the_comment(self):
        bad = [{"id": str(i), "name": f"test {i}", "seconds": 1, "verdict": "failed", "attempts": 2, "message": "no", "command": f"run {i}", "file": "x.py", "line": i} for i in range(1, 5)]
        run = report.assemble(self.PLAN, self.jobs(*bad), self.ABOUT)
        self.assertEqual((run["outcome"], record.validate(run)), ("failed", []))
        text = report.comment(run, "https://example.com/1")
        self.assertTrue(text.startswith(report.MARK))
        for i in range(1, 5):
            self.assertIn(f"`run {i}`", text)
        self.assertEqual(len(report.failures(run)), 4)

    def test_the_failures_read_back_out_of_the_comment(self):
        bad = [{"id": "1", "name": "a › b", "seconds": 1, "verdict": "failed", "attempts": 2, "message": "two\nlines", "command": "run 'x'", "file": "x.py", "line": 7, "output": "a ``` b\nc"},
               {"id": "2", "name": "timed", "seconds": 1, "verdict": "timed-out", "attempts": 1, "message": "slow", "command": "run `y`"}]
        got = report.read(report.comment(report.assemble(self.PLAN, self.jobs(*bad, steps=[{"name": "s", "owner": "standards", "seconds": 1, "ok": False}]), self.ABOUT), "u"))
        self.assertEqual([(g["name"], g["suite"], g["file"], g["line"], g["message"], g["command"], g["output"]) for g in got],
                         [("a › b", "a", "x.py", 7, "two\nlines", "run 'x'", "a ``` b\nc"), ("timed", "a", None, None, "slow", "run `y`", None)])

    def test_a_job_that_never_reported_is_waited_for_not_passed(self):
        run = report.assemble(self.PLAN, self.jobs()[:1], self.ABOUT)
        self.assertEqual(run["outcome"], "pending")
        self.assertIn("Not this repository's to fix", report.comment(run))

    def test_a_quarantined_test_is_said_and_does_not_block(self):
        run = report.assemble(self.PLAN, self.jobs({"id": "t", "name": "t", "seconds": 1, "verdict": "failed", "attempts": 2}), self.ABOUT, {"a::t"})
        self.assertEqual(run["outcome"], "passed")
        self.assertIn("1 quarantined test", report.comment(run))

    def test_a_failure_no_pull_request_shows_is_one_issue_that_closes_by_itself(self):
        bad = {"id": "t", "name": "t", "seconds": 1, "verdict": "failed", "attempts": 2, "message": "no"}
        red = {**report.assemble(self.PLAN, self.jobs(bad), self.ABOUT), "mode": "main"}
        green = {**report.assemble(self.PLAN, self.jobs(), self.ABOUT), "mode": "main"}
        self.assertIsNone(report.issue({**red, "mode": "pr"}, "u"))
        self.assertIsNone(report.issue({**red, "outcome": "pending"}, "u"))
        issues, sent = [{"number": 1, "body": "someone's"}], []

        def call(method, path, body=None, **_):
            sent.append((method, path))
            if method == "POST" and path.endswith("/issues"):
                issues.append({"number": 2, **body})
            elif method == "PATCH" and body.get("state") == "closed":
                issues.pop()
        with mock.patch.object(github, "every", side_effect=lambda *a, **k: list(issues)), mock.patch.object(github, "call", side_effect=call):
            github.upsert_issue("o/r", *report.issue(green, "u"))
            self.assertEqual(sent, [])
            for _ in range(2):
                github.upsert_issue("o/r", *report.issue(red, "u"))
            github.upsert_issue("o/r", *report.issue(green, "u"))
        self.assertEqual(sent, [("POST", "repos/o/r/issues"), ("PATCH", "repos/o/r/issues/2"), ("POST", "repos/o/r/issues/2/comments"), ("PATCH", "repos/o/r/issues/2")])

    def test_a_huge_report_fits_a_comment(self):
        bad = [{"id": str(i), "name": f"test {i}", "seconds": 1, "verdict": "failed", "attempts": 1, "message": "m" * 500, "output": "o\n" * 5000} for i in range(400)]
        self.assertLess(len(report.comment(report.assemble(self.PLAN, self.jobs(*bad), self.ABOUT), "u")), 65_000)

    def test_annotations_escape_what_github_reads(self):
        line = report.annotations(self.jobs({"name": "a: b, c", "seconds": 1, "verdict": "failed", "attempts": 1, "message": "50%\nmore", "file": "x.py", "line": 3}))[0]
        self.assertEqual(line, "::error file=x.py,line=3,title=a%3A b%2C c::50%25%0Amore")


class Changes(unittest.TestCase):
    def test_files_and_lines_since_the_branch_began(self):
        root = repo({"a": "1\n2\n3\n", "b": "x\n"})
        first = git(root, "rev-parse", "HEAD").strip()
        (root / "a").write_text("1\ntwo\n3\n4\n")
        (root / "new").write_text("n\n")
        self.assertEqual(changes.files(root, first), ["a", "new"])
        self.assertEqual(changes.lines(root, first), {"a": {2, 4}, "new": {1}})


if __name__ == "__main__":
    unittest.main()
