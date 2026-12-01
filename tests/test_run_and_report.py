"""run_stage.py and report.py: retries, flaky results, blocked stages, error lines, the summary."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

CI = Path(__file__).resolve().parent.parent / "ci"
sys.path.insert(0, str(CI))
import report  # noqa: E402
import run_stage  # noqa: E402


def stage(name: str, run, **kw) -> dict:
    s = {"id": name, "label": name, "name": name, "run": run if isinstance(run, list) else [run],
         "before": [], "on-failure": [], "setup": [], "env": {}, "secrets": [], "timeout": 5, "retry": 1,
         "needs": []}
    s.update(kw)
    return s


class Runner(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def run_stage(self, s: dict, secrets: dict | None = None) -> tuple[int, dict]:
        env = {**os.environ, "STAGE_JSON": json.dumps(s), "SECRETS_JSON": json.dumps(secrets or {}),
               "CI_RESULTS_DIR": os.path.join(self.dir, "results"),
               "GITHUB_STEP_SUMMARY": os.path.join(self.dir, "summary.md")}
        code = subprocess.run([sys.executable, str(CI / "run_stage.py")], cwd=self.dir, env=env,
                              capture_output=True, text=True).returncode
        return code, json.loads((Path(self.dir) / "results" / f"{s['id']}.json").read_text())

    def test_pass(self):
        code, r = self.run_stage(stage("a", "true"))
        self.assertEqual((code, r["status"], r["attempts"]), (0, "passed", 1))

    def test_flaky_passes_on_retry_and_says_why(self):
        code, r = self.run_stage(stage("a", 'if [ -f once ]; then exit 0; fi; touch once; echo "Error: socket hang up"; exit 1'))
        self.assertEqual((code, r["status"], r["attempts"]), (0, "flaky", 2))
        self.assertEqual(r["first_errors"], ["Error: socket hang up"])

    def test_failure_after_retry(self):
        code, r = self.run_stage(stage("a", ['echo ok', 'echo "--- FAIL: TestX (0.01s)"; exit 1']))
        self.assertEqual((code, r["status"], r["attempts"]), (1, "failed", 2))
        self.assertEqual(r["failed_command"], 'echo "--- FAIL: TestX (0.01s)"; exit 1')
        self.assertIn("--- FAIL: TestX (0.01s)", r["errors"])

    def test_no_retry(self):
        code, r = self.run_stage(stage("a", "exit 3", retry=0))
        self.assertEqual((code, r["attempts"]), (1, 1))

    def test_blocked_by_a_failed_need(self):
        self.run_stage(stage("build", "exit 1", retry=0))
        code, r = self.run_stage(stage("e2e", "touch ran", needs=["build"]))
        self.assertEqual((code, r["status"]), (1, "skipped"))
        self.assertFalse((Path(self.dir) / "ran").exists())

    def test_only_listed_secrets_reach_the_commands(self):
        code, _ = self.run_stage(stage("a", '[ "$A" = 1 ] && [ -z "${B:-}" ]', secrets=["A"]), {"A": "1", "B": "2"})
        self.assertEqual(code, 0)

    def test_runner_reported_flaky_tests(self):
        out = 'printf "  1 flaky\\n    [webkit] › a.spec.ts:3:1 › opens\\n  9 passed (3s)\\n"'
        code, r = self.run_stage(stage("a", out))
        self.assertEqual((code, r["status"]), (0, "flaky"))
        self.assertEqual(r["first_errors"], ["[webkit] › a.spec.ts:3:1 › opens"])

    def test_results_stay_out_of_the_checkout(self):
        self.run_stage(stage("a", "true"))
        self.assertFalse((Path(self.dir) / ".ci-results").exists())

    def test_before_failure_is_not_retried(self):
        code, r = self.run_stage(stage("a", "true", before=["echo 'npm ERR! missing'; exit 1"]))
        self.assertEqual((code, r["status"], r["attempts"]), (1, "failed", 0))


class ErrorLines(unittest.TestCase):
    def test_picks_errors_and_strips_colour(self):
        log = ["compiling\n", "\x1b[31merror[E0308]: mismatched types\x1b[0m\n", "  --> src/a.rs:3\n", "0 failed\n"]
        self.assertEqual(run_stage.error_lines(log), ["error[E0308]: mismatched types"])

    def test_falls_back_to_the_end(self):
        self.assertEqual(run_stage.error_lines(["a\n", "b\n"]), ["a", "b"])


class Report(unittest.TestCase):
    def test_verdicts(self):
        p = {"stages": ["a", "b"], "sync": []}
        ok = [{"id": "a", "status": "passed"}, {"id": "b", "status": "flaky"}]
        self.assertEqual(report.verdict(p, ok, {})[0], "flaky")
        bad = [{"id": "a", "status": "passed", "label": "a"}, {"id": "b", "status": "missing", "label": "b"}]
        self.assertEqual(report.verdict(p, bad, {})[0], "failed")
        self.assertEqual(report.verdict({**p, "sync": [{"file": "f", "message": "m"}]}, ok, {})[0], "failed")
        self.assertEqual(report.verdict(p, ok, {"publish": "failure"})[0], "failed")
        # A passed gate with a skipped publish released nothing: that is not a success.
        rel = {**p, "release": {"tag": "v1.0.0"}}
        # The run summary of a release (this once raised NameError in the gate).
        with tempfile.NamedTemporaryFile("r", suffix=".md") as fh, mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": fh.name}):
            done = [{**r, "label": r["id"]} for r in ok]
            report.write_summary({**p, "release": {"tag": "v1.0.0"}, "mode": "release"}, done, "passed", [], [])
            self.assertIn("release: passed", fh.read())
        self.assertEqual(report.verdict(rel, ok, {"required": "success", "publish": "skipped"})[0], "failed")
        self.assertEqual(report.verdict(rel, ok, {"required": "success", "publish": "success"})[0], "flaky")
        self.assertEqual(report.verdict(p, ok, {"required": "success", "publish": "skipped"})[0], "flaky")  # no release planned

    def test_message_is_plain_text(self):
        p = {"mode": "ci", "stages": ["unit", "static"]}
        failed = [{"label": "unit", "failed_command": "cargo test", "errors": ["test x ... FAILED"]}]
        results = failed + [{"label": "static", "status": "passed"}]
        ctx = {"name": "moi", "where": "#4", "title": "Fix the parser"}
        title, body, tags, prio = report.message(p, ctx, "failed", failed, [], results)
        self.assertEqual(title, "moi · #4 · CI failed: unit")  # the ❌ comes from the tag
        self.assertEqual(body, "Fix the parser\n✗ unit  ›  cargo test\n   test x ... FAILED\n✓ static")
        self.assertNotIn("**", body)
        self.assertEqual((tags, prio), ("x", "4"))

    def test_flaky_and_release_headlines(self):
        flaky = [{"label": "e2e", "first_errors": ["Error: reset"]}]
        title, body, tags, _ = report.message({"mode": "ci"}, {"name": "a", "where": "main", "title": ""},
                                              "flaky", [], flaky, [{"label": "unit", "status": "passed"}])
        self.assertEqual(title, "a · main · CI passed, 1 flaky")
        self.assertEqual(body, "⚠ e2e passed on retry\n   Error: reset\n✓ unit")
        title, _, _, _ = report.message({"mode": "release", "release": {"tag": "v1.2.0"}},
                                        {"name": "a", "where": "v1.2.0", "title": ""}, "passed", [], [], [])
        self.assertEqual(title, "a · v1.2.0 · Release v1.2.0 published")

if __name__ == "__main__":
    unittest.main()
