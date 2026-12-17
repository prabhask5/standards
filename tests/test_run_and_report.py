"""run_stage.py and report.py: retries, flaky results, blocked stages, error lines, the summary."""

import contextlib
import io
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


def docker_works() -> bool:
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


# A stage that fails the first time it runs. The count is kept in $STATE, outside the checkout and
# the temporary directories: the one thing a retry does not put back.
FAIL_ONCE = 'n=$(cat "$STATE/count" 2>/dev/null || echo 0); echo $((n + 1)) > "$STATE/count"; '


class Runner(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.ws = Path(self.dir) / "ws"       # the checkout the stage runs in
        self.state = Path(self.dir) / "state"
        self.ws.mkdir()
        self.state.mkdir()
        self.output = ""

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=self.ws,
                       check=True, capture_output=True)

    def run_stage(self, s: dict, secrets: dict | None = None) -> tuple[int, dict]:
        s = {**s, "env": {"STATE": str(self.state), **s.get("env", {})}}
        env = {**os.environ, "STAGE_JSON": json.dumps(s), "SECRETS_JSON": json.dumps(secrets or {}),
               "CI_RESULTS_DIR": os.path.join(self.dir, "results"), "RUNNER_TEMP": self.dir,
               "GITHUB_STEP_SUMMARY": os.path.join(self.dir, "summary.md"), "CI_OUTAGE_WAITS": "0,0"}
        p = subprocess.run([sys.executable, str(CI / "run_stage.py")], cwd=self.ws, env=env,
                           capture_output=True, text=True)
        self.output = p.stdout + p.stderr
        return p.returncode, json.loads((Path(self.dir) / "results" / f"{s['id']}.json").read_text())

    def test_pass(self):
        code, r = self.run_stage(stage("a", "true"))
        self.assertEqual((code, r["status"], r["attempts"]), (0, "passed", 1))

    def test_flaky_passes_on_retry_and_says_why(self):
        code, r = self.run_stage(stage("a", FAIL_ONCE + '[ "$n" -gt 0 ] && exit 0; echo "Error: socket hang up"; exit 1'))
        self.assertEqual((code, r["status"], r["attempts"]), (0, "flaky", 2))
        self.assertEqual(r["first_errors"], ["Error: socket hang up"])

    # A retry starts from a clean slate: a test never has to know it is being retried.
    def test_a_retry_does_not_see_the_files_the_first_attempt_left(self):
        self.git("init", "-q")
        (self.ws / "README").write_text("x\n")
        self.git("add", "README")
        self.git("commit", "-qm", "init")
        check = '[ ! -e left ] && [ ! -e "$TMPDIR/left" ] && [ ! -e "$RUNNER_TEMP/left" ] && [ ! -e out/deep/left ]'
        leave = 'touch left "$TMPDIR/left" "$RUNNER_TEMP/left"; mkdir -p out/deep && touch out/deep/left'
        code, r = self.run_stage(stage("a", f"{FAIL_ONCE}{check}; {leave}; [ $n -gt 0 ]"))
        self.assertEqual((code, r["status"], r["attempts"]), (0, "flaky", 2), self.output)
        self.assertIn("Reset before attempt 2", self.output)

    def test_a_retry_gets_tracked_files_back_as_they_were(self):
        self.git("init", "-q")
        (self.ws / "data.txt").write_text("original\n")
        (self.ws / "gone.txt").write_text("here\n")
        self.git("add", ".")
        self.git("commit", "-qm", "init")
        check = 'grep -qx original data.txt && [ -e gone.txt ]'
        code, r = self.run_stage(stage("a", f"{FAIL_ONCE}{check}; echo changed > data.txt; rm gone.txt; [ $n -gt 0 ]"))
        self.assertEqual((code, r["status"], r["attempts"]), (0, "flaky", 2), self.output)
        self.assertIn("restored 2 tracked files", self.output)

    def test_untracked_files_from_before_the_stage_are_put_back(self):
        # what a download step leaves in the checkout, moved away by the first attempt
        (self.ws / "dist.tar.gz").write_text("artifact\n")
        code, r = self.run_stage(stage("a", f'{FAIL_ONCE}grep -q artifact dist.tar.gz; mv dist.tar.gz "$TMPDIR/"; [ $n -gt 0 ]'))
        self.assertEqual((code, r["status"]), (0, "flaky"), self.output)

    def test_before_runs_again_for_each_attempt(self):
        code, r = self.run_stage(stage("a", f'{FAIL_ONCE}[ -e marker ] && [ $n -gt 0 ]',
                                       before=['echo x >> "$STATE/before"; [ ! -e marker ]; touch marker']))
        self.assertEqual((code, r["status"]), (0, "flaky"), self.output)
        self.assertEqual((self.state / "before").read_text(), "x\nx\n")

    def test_declared_caches_survive_the_reset(self):
        self.git("init", "-q")
        (self.ws / ".gitignore").write_text("target/\nnode_modules/\n")
        self.git("add", ".")
        self.git("commit", "-qm", "init")
        build = 'mkdir -p target/debug target/tmp node_modules/x && touch target/debug/built node_modules/x/i target/tmp/t'
        check = '[ -e target/debug/built ] && [ -e node_modules/x/i ] && [ ! -e target/tmp/t ]'
        code, r = self.run_stage(stage("a", f'{FAIL_ONCE}if [ $n -gt 0 ]; then {check}; else {build}; exit 1; fi',
                                       setup=["node", "rust"]))
        self.assertEqual((code, r["status"]), (0, "flaky"), self.output)

    def test_reset_commands_run_and_a_failing_one_stops_the_retry(self):
        code, r = self.run_stage(stage("a", f'{FAIL_ONCE}[ -e "$STATE/reset" ] && [ $n -gt 0 ]',
                                       reset=['touch "$STATE/reset"']))
        self.assertEqual((code, r["status"]), (0, "flaky"), self.output)
        (self.state / "count").unlink()
        code, r = self.run_stage(stage("b", f'{FAIL_ONCE}echo "Error: first"; exit 1', reset=["exit 3"]))
        self.assertEqual((code, r["status"], r["attempts"]), (1, "failed", 1), self.output)
        self.assertEqual((self.state / "count").read_text(), "1\n")  # run once: no retry on a dirty runner
        self.assertIn("reset command failed: exit 3", r["errors"][0])
        self.assertEqual(r["first_errors"], ["Error: first"])

    def test_a_background_process_of_the_first_attempt_is_stopped(self):
        # $((…)) so that only the sleep itself has "sleep 4242" in its command line
        code, r = self.run_stage(stage("a", f'{FAIL_ONCE}! pgrep -f "^sleep 4242$" >/dev/null; '
                                       '(sleep $((4000 + 242)) >/dev/null 2>&1 &); [ $n -gt 0 ]'))
        self.assertEqual((code, r["status"]), (0, "flaky"), self.output)

    @unittest.skipUnless(docker_works(), "needs Docker (CI's runners have it)")
    def test_docker_containers_and_volumes_of_the_first_attempt_are_gone(self):
        tag = f"ci-slate-{os.getpid()}"
        subprocess.run(["docker", "run", "-d", "--name", f"{tag}-old", "busybox", "sleep", "600"], check=True, capture_output=True)
        self.addCleanup(subprocess.run, ["docker", "rm", "-fv", f"{tag}-old", f"{tag}-new"], capture_output=True)
        self.addCleanup(subprocess.run, ["docker", "volume", "rm", "-f", f"{tag}-vol"], capture_output=True)
        check = (f'[ -z "$(docker ps -aq --filter name={tag}-new)" ] && ! docker volume inspect {tag}-vol >/dev/null 2>&1 '
                 f'&& [ -n "$(docker ps -q --filter name={tag}-old)" ]')
        start = f'docker volume create {tag}-vol >/dev/null && docker run -d --name {tag}-new -v {tag}-vol:/v busybox sleep 600'
        code, r = self.run_stage(stage("a", f'{FAIL_ONCE}{check}; {start}; [ $n -gt 0 ]'))
        self.assertEqual((code, r["status"]), (0, "flaky"), self.output)
        self.assertIn(f"{tag}-new", self.output)

    def test_failure_after_retry(self):
        code, r = self.run_stage(stage("a", ['echo ok', 'echo "--- FAIL: TestX (0.01s)"; exit 1']))
        self.assertEqual((code, r["status"], r["attempts"]), (1, "failed", 2))
        self.assertEqual(r["failed_command"], 'echo "--- FAIL: TestX (0.01s)"; exit 1')
        # the test runner's own report of the failure: the test, and the command that runs it alone
        self.assertEqual(r["errors"][:2], ["✗ TestX", "  $ go test -run '^TestX$' ./..."])
        self.assertEqual([t["name"] for t in r["failed_tests"]], ["TestX"])
        self.assertNotIn("unfinished", r)  # a stage that ran to the end failed for real

    def test_a_runner_stopped_mid_stage_leaves_an_unfinished_failure(self):
        # What a cancelled (or timed-out) job leaves behind: the gate of a cancelled run reads it as not run.
        code, r = self.run_stage(stage("a", "kill -9 $PPID", retry=0))
        self.assertEqual((code, r["status"], r.get("unfinished")), (-9, "failed", True))

    def test_no_retry(self):
        code, r = self.run_stage(stage("a", "exit 3", retry=0))
        self.assertEqual((code, r["attempts"]), (1, 1))

    def test_blocked_by_a_failed_need(self):
        self.run_stage(stage("build", "exit 1", retry=0))
        code, r = self.run_stage(stage("e2e", "touch ran", needs=["build"]))
        self.assertEqual((code, r["status"]), (1, "skipped"))
        self.assertFalse((Path(self.dir) / "ran").exists())

    def test_needs_are_checked_before_the_job_sets_anything_up(self):
        # needs.py, the stage action's first step: a stage whose need failed is not run at all
        self.run_stage(stage("build", "exit 1", retry=0))
        out = Path(self.dir) / "output"
        env = {**os.environ, "STAGE_JSON": json.dumps(stage("e2e", "touch ran", needs=["build"])),
               "CI_RESULTS_DIR": os.path.join(self.dir, "results"), "GITHUB_OUTPUT": str(out)}
        p = subprocess.run([sys.executable, str(CI / "needs.py")], cwd=self.ws, env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0)  # the gate fails, naming build; this job is not another red one
        self.assertEqual(out.read_text(), "run=false\n")
        r = json.loads((Path(self.dir) / "results" / "e2e.json").read_text())
        self.assertEqual((r["status"], r["errors"]), ("skipped", ["Not run: build failed."]))
        self.assertIn("::notice title=e2e not run::build", p.stdout)
        # a need that passed: run
        env["STAGE_JSON"] = json.dumps(stage("lint", "true", needs=["e2e-free"]))
        out.unlink()
        subprocess.run([sys.executable, str(CI / "needs.py")], cwd=self.ws, env=env, check=True, capture_output=True)
        self.assertEqual(out.read_text(), "run=true\n")

    def test_only_listed_secrets_reach_the_commands(self):
        code, _ = self.run_stage(stage("a", '[ "$A" = 1 ] && [ -z "${B:-}" ]', secrets=["A"]), {"A": "1", "B": "2"})
        self.assertEqual(code, 0)

    def test_runner_reported_flaky_tests(self):
        out = 'printf "  1 flaky\\n    [webkit] › a.spec.ts:3:1 › opens\\n  9 passed (3s)\\n"'
        code, r = self.run_stage(stage("a", out))
        self.assertEqual((code, r["status"]), (0, "flaky"))
        self.assertEqual(r["first_errors"], ["[webkit] › a.spec.ts:3:1 › opens"])

    def test_tests_the_runner_retried_itself_get_the_diagnostics(self):
        # stellar's two-device test passed on Playwright's own retry after Realtime delivered
        # nothing for 2.6 minutes, and the stage's `on-failure` (the stack's logs) never ran: what
        # the services did in that time was lost.
        out = 'printf "  1 flaky\\n    [webkit] › a.spec.ts:3:1 › opens\\n  9 passed (3s)\\n"'
        code, r = self.run_stage(stage("a", out, **{"on-failure": ['echo "the stack said"']}))
        self.assertEqual((code, r["status"]), (0, "flaky"))
        self.assertIn("Diagnostics (flaky): echo", self.output)
        self.assertIn("the stack said", self.output)
        # a stage that simply passed runs none
        self.run_stage(stage("b", "true", **{"on-failure": ['echo "the stack said"']}))
        self.assertNotIn("the stack said", self.output)

    def fake_docker(self, compose_up: str = "exit 0") -> dict:
        """A `docker` on PATH that records its arguments; `compose up` does `compose_up`."""
        bin_dir = Path(self.dir) / "bin"
        bin_dir.mkdir(exist_ok=True)
        (bin_dir / "docker").write_text(
            "#!/bin/bash\n"
            f'echo "$*" >> "{self.state}/docker"\n'
            'case "$*" in\n'
            '  *" config --format json") echo \'{"services":{"db":{"ports":[{"published":"5432"}]}}}\' ;;\n'
            f'  *" up -d --wait"*) {compose_up} ;;\n'
            '  *" logs "*) echo "the db said hello" ;;\n'
            'esac\n')
        (bin_dir / "docker").chmod(0o755)
        return {"PATH": f"{bin_dir}:{os.environ['PATH']}", "CI_SERVICES_PORT_WAIT": "0"}

    def test_services_are_started_and_their_logs_said_on_failure(self):
        env = self.fake_docker()
        code, r = self.run_stage(stage("a", "echo failing; exit 1", retry=0, services=["dev/compose.yml"], env=env))
        self.assertEqual((code, r["status"]), (1, "failed"))
        calls = (self.state / "docker").read_text().splitlines()
        self.assertIn("compose -f dev/compose.yml up -d --wait", calls)
        self.assertIn("compose -f dev/compose.yml logs --no-color --tail 300", calls)
        self.assertIn("the db said hello", self.output)
        # the ports the services publish were looked at first
        self.assertEqual(calls[0], "compose -f dev/compose.yml config --format json")

    def test_services_that_do_not_start_are_setup(self):
        env = self.fake_docker('echo "container db is unhealthy"; exit 1')
        code, r = self.run_stage(stage("a", "true", services=["dev/compose.yml"], env=env))
        self.assertEqual((code, r["status"], r["attempts"]), (1, "failed", 0))
        self.assertIn("docker compose -f dev/compose.yml up -d --wait", r["failed_command"])
        # what the services said is in the log
        self.assertIn("the db said hello", self.output)

    def test_ports_published_by_services(self):
        config = {"services": {"db": {"ports": [{"published": "54322", "target": 5432}, {"published": 8080}]},
                               "web": {"ports": [{"target": 80}]}}}
        self.assertEqual(run_stage.published_ports(config, (32768, 60999)), [54322])
        self.assertEqual(run_stage.published_ports(config, (1024, 65535)), [8080, 54322])

    def test_results_stay_out_of_the_checkout(self):
        self.run_stage(stage("a", "true"))
        self.assertFalse((Path(self.dir) / ".ci-results").exists())

    def test_before_failure_is_not_retried(self):
        # `before` runs again for each attempt, but a failure in it is setup, not a flaky test.
        code, r = self.run_stage(stage("a", "true", before=["echo x >> \"$STATE/before\"; echo 'npm ERR! missing'; exit 1"]))
        self.assertEqual((code, r["status"], r["attempts"]), (1, "failed", 0))
        self.assertEqual((self.state / "before").read_text(), "x\n")

    def test_an_outage_in_before_is_tried_again(self):
        # moi's integration: its services' images, pulled in `before`, were refused by Docker Hub.
        code, r = self.run_stage(stage("a", "true", before=[FAIL_ONCE + f'if [ "$n" = 0 ]; then {DOCKER_REFUSED}; fi']))
        self.assertEqual((code, r["status"], r["attempts"]), (0, "passed", 2))
        self.assertEqual(r["outages"], ["Docker Hub refused the image download"])

    def test_an_outage_is_tried_again_without_retry_and_is_not_flaky(self):
        code, r = self.run_stage(stage("a", FAIL_ONCE + f'if [ "$n" = 0 ]; then {DOCKER_REFUSED}; fi', retry=0))
        self.assertEqual((code, r["status"], r["attempts"]), (0, "passed", 2))
        self.assertIn("passed on attempt 2, after: Docker Hub refused", (Path(self.dir) / "summary.md").read_text())

    def test_a_lasting_outage_fails_with_its_cause(self):
        code, r = self.run_stage(stage("a", DOCKER_REFUSED))
        # one attempt, and one after each wait; the stage's own retry is not spent on an outage
        self.assertEqual((code, r["status"], r["attempts"]), (1, "failed", 3))
        self.assertEqual(r["outage"], "Docker Hub refused the image download")
        self.assertIn("a: Docker Hub refused the image download", self.output)

    def test_an_outage_does_not_use_the_retry_the_code_needs(self):
        # attempt 1: the registry; attempt 2: the test itself; attempt 3: passes. Flaky, for the test.
        run = FAIL_ONCE + (f'if [ "$n" = 0 ]; then {DOCKER_REFUSED}; fi; '
                           'if [ "$n" = 1 ]; then echo "--- FAIL: TestX"; exit 1; fi')
        code, r = self.run_stage(stage("a", run))
        self.assertEqual((code, r["status"], r["attempts"]), (0, "flaky", 3))
        self.assertEqual(r["first_errors"], ["--- FAIL: TestX"])
        self.assertEqual(r["outages"], ["Docker Hub refused the image download"])

    def test_every_failed_test_is_named_with_its_command_not_the_noise_around_it(self):
        # moi's unit stage, 2026-12-16: the program under test logs errors on purpose, and those
        # were the lines shown, while the failing test was further down.
        out = ("echo 'moi: error: ERROR: dump failed for outline-postgres'; "
               "echo '     Running tests/backup.rs (target/debug/deps/backup-1a2b)'; "
               "echo 'test a ... ok'; echo 'test b ... FAILED'; echo; echo 'failures:'; echo; "
               "echo '---- b stdout ----'; echo \"thread 'b' panicked at tests/backup.rs:9:5:\"; "
               "echo 'assertion failed: kept'; echo; echo 'failures:'; echo '    b'; "
               "echo '     Running tests/monitors.rs (target/debug/deps/monitors-3c4d)'; "
               "echo '---- c stdout ----'; echo \"thread 'c' panicked at tests/monitors.rs:1:1:\"; echo; echo 'failures:'; "
               "exit 101")
        code, r = self.run_stage(stage("a", out, retry=0))
        self.assertEqual(code, 1)
        self.assertEqual([(t["name"], t["repro"]) for t in r["failed_tests"]], [
            ("b", "cargo test --test backup -- --exact b"), ("c", "cargo test --test monitors -- --exact c")])
        self.assertNotIn("outline-postgres", "\n".join(r["errors"]))
        self.assertIn("assertion failed: kept", r["failed_tests"][0]["lines"])
        # one annotation for each, which `gh run view` lists
        self.assertIn("::error title=a: b::$ cargo test --test backup -- --exact b", self.output)
        self.assertIn("::error title=a: c::", self.output)
        self.assertIn("2 tests failed", (Path(self.dir) / "summary.md").read_text())

    def test_cargo_test_goes_on_past_the_first_binary_that_fails(self):
        # a stand-in for cargo, which says what it was asked
        bin_dir = Path(self.dir) / "bin"
        bin_dir.mkdir()
        (bin_dir / "cargo").write_text('#!/bin/sh\necho "cargo $*" >> "$STATE/args"\n')
        (bin_dir / "cargo").chmod(0o755)
        s = stage("a", ["cargo test --all-features -- --ignored", "cargo nextest run", "cargo test --no-fail-fast"],
                    env={"PATH": f"{bin_dir}:{os.environ['PATH']}"})
        code, _ = self.run_stage(s)
        self.assertEqual(code, 0)
        self.assertEqual((self.state / "args").read_text().splitlines(), [
            "cargo test --no-fail-fast --all-features -- --ignored", "cargo nextest run --no-fail-fast",
            "cargo test --no-fail-fast"])

    def test_keep_going_runs_every_command_and_names_each_that_failed(self):
        code, r = self.run_stage(stage("lint", ["echo 'error: fmt'; exit 1", "touch \"$STATE/second\"",
                                                "echo 'error: clippy'; exit 1"], retry=0, **{"keep-going": True}))
        self.assertEqual((code, r["status"]), (1, "failed"))
        self.assertTrue((self.state / "second").exists())
        self.assertEqual(r["failed_commands"], ["echo 'error: fmt'; exit 1", "echo 'error: clippy'; exit 1"])
        self.assertEqual(r["errors"], ["error: fmt", "error: clippy"])  # both findings, from one run
        # without it, the first failure ends the attempt
        code, r = self.run_stage(stage("lint2", ["exit 1", "touch \"$STATE/third\""], retry=0))
        self.assertFalse((self.state / "third").exists())
        self.assertNotIn("failed_commands", r)

    def test_rust_builds_without_debug_info_unless_the_stage_says(self):
        code, _ = self.run_stage(stage("a", 'echo "$CARGO_PROFILE_DEV_DEBUG $CARGO_INCREMENTAL" > "$STATE/env"', setup=["rust"]))
        self.assertEqual((self.state / "env").read_text(), "0 0\n")
        code, _ = self.run_stage(stage("b", 'echo "$CARGO_PROFILE_DEV_DEBUG" > "$STATE/env"', setup=["rust"],
                                       env={"CARGO_PROFILE_DEV_DEBUG": "1"}))
        self.assertEqual((self.state / "env").read_text(), "1\n")

    def test_a_cache_path_survives_the_reset_and_the_rest_does_not(self):
        # attempt 1 fills the cache and leaves other things in build/ and the checkout; attempt 2 looks
        run = FAIL_ONCE + ('if [ "$n" = 0 ]; then mkdir -p build/.ccache build/dev && echo 0 > build/.ccache/objects && '
                           'touch build/dev/object leftover && exit 1; fi; cp build/.ccache/objects "$STATE/seen"; '
                           'for f in leftover build/dev; do test ! -e "$f" || echo "$f survived" >> "$STATE/seen"; done')
        code, r = self.run_stage(stage("a", run, cache=["build/.ccache"]))
        self.assertEqual((code, r["attempts"]), (0, 2), self.output)
        self.assertEqual((self.state / "seen").read_text(), "0\n")  # attempt 1's cache, and nothing else of it

    def test_an_incus_vm_of_the_first_attempt_is_gone_before_the_retry(self):
        # moi's restore end to end, 2026-12-16: Arch's mirror timed out, the attempt was tried again,
        # and its `incus init` failed on the VM the first attempt had made.
        bin_dir = Path(self.dir) / "bin"
        bin_dir.mkdir()
        (bin_dir / "sudo").write_text('#!/bin/sh\n[ "$1" = -n ] && shift\nexec "$@"\n')
        (bin_dir / "incus").write_text(FAKE_INCUS)
        for f in ("sudo", "incus"):
            (bin_dir / f).chmod(0o755)
        (self.state / "incus.json").write_text('[{"project": "default", "name": "kept-from-before"}]')
        run = FAIL_ONCE + 'incus init images:debian/13 moi-e2e-old && if [ "$n" = 0 ]; then exit 1; fi'
        with mock.patch.dict(os.environ, {"PATH": f"{bin_dir}:{os.environ['PATH']}", "INCUS_STATE": str(self.state / "incus.json")}):
            code, r = self.run_stage(stage("e2e", run))
        self.assertEqual((code, r["status"], r["attempts"]), (0, "flaky", 2), self.output)
        self.assertIn("removed 1 Incus instance: moi-e2e-old", self.output)
        # what was there before the stage stays
        self.assertIn("kept-from-before", (self.state / "incus.json").read_text())


FAKE_INCUS = """#!/usr/bin/env python3
import json, os, sys
f = os.environ["INCUS_STATE"]
state = json.load(open(f)) if os.path.exists(f) else []
a = sys.argv[1:]
if a[:1] == ["list"]:
    print(json.dumps(state))
elif a[:3] == ["storage", "volume", "list"]:
    print("[]")
elif a[:1] == ["init"]:
    if any(i["name"] == a[2] for i in state):
        sys.exit("Error: Failed creating instance record: Add instance info to the database: This \\"instances\\" entry already exists")
    state.append({"project": "default", "name": a[2]})
elif a[:1] == ["delete"]:
    state = [i for i in state if i["name"] != a[-1]]
json.dump(state, open(f, "w"))
"""


DOCKER_REFUSED = ("""echo 'docker: Error response from daemon: Head "https://registry-1.docker.io/v2/library/ubuntu/"""
                  """manifests/24.04": unauthorized: incorrect username or password'; exit 125""")


class Outage(unittest.TestCase):
    # Lines from moi's run of 2026-12-16, timestamps and all.
    def test_docker_hub(self):
        log = ["2026-12-16T21:13:11.4985312Z Unable to find image 'axllent/mailpit:v1.21' locally\n",
               '2026-12-16T21:13:11.4986840Z docker: Error response from daemon: Head "https://registry-1.docker.io'
               '/v2/axllent/mailpit/manifests/v1.21": unauthorized: incorrect username or password\n']
        self.assertEqual(run_stage.outage(log), "Docker Hub refused the image download")
        self.assertEqual(run_stage.outage(["toomanyrequests: You have reached your pull rate limit.\n"]),
                         "Docker Hub's pull limit was reached")
        blob = ('failed to copy: httpReadSeeker: failed open: failed to do request: Get "https://production.cloudfront'
                '.docker.com/registry-v2/docker/registry/v2/blobs/sha256/ab/abc/data?X-Amz-Algorithm=x": EOF\n')
        self.assertEqual(run_stage.outage([blob]), "Docker Hub refused the image download")
        self.assertEqual(run_stage.outage(['Error response from daemon: Get "https://quay.io/v2/": EOF\n']),
                         "The image registry quay.io refused the download")

    def test_package_mirrors(self):
        pacman = "error: failed retrieving file 'core.db' from mirrors.example.org : Connection timeout after 10001 ms\n"
        apt = ("E: Failed to fetch http://security.example.com/ubuntu/dists/noble-security/main/binary-amd64/Packages.xz  "
               "File has unexpected size (1312668 != 1313748). Mirror sync in progress? [IP: 192.0.2.1 80]\n")
        dnf = "Curl error (28): Timeout was reached for https://mirrors.example.org/metalink?repo=fedora [Connection timed out]\n"
        zypper = "Download (curl) error for 'https://download.example.org/repo/repodata/repomd.xml':\n"
        self.assertEqual(run_stage.outage([pacman]), "A Linux package mirror failed (mirrors.example.org)")
        self.assertEqual(run_stage.outage([apt]), "A Linux package mirror failed (security.example.com)")
        self.assertEqual(run_stage.outage([dnf]), "A Linux package mirror failed (mirrors.example.org)")
        self.assertEqual(run_stage.outage([zypper]), "A Linux package mirror failed (download.example.org)")

    def test_not_an_outage(self):
        # a package that does not exist is the code's mistake, not the mirror's
        self.assertEqual(run_stage.outage(["E: Failed to fetch http://deb.example.com/pool/x.deb  404  Not Found\n"]), "")
        self.assertEqual(run_stage.outage(["--- FAIL: TestX\n", "exit status 1\n"]), "")
        # only the end of the output is read: an outage a test printed long before it failed is not the cause
        early = ['Error response from daemon: Head "https://registry-1.docker.io/v2/x/manifests/1": EOF\n']
        self.assertEqual(run_stage.outage(early + ["ok\n"] * run_stage.OUTAGE_TAIL + ["--- FAIL: TestX\n"]), "")


class ErrorLines(unittest.TestCase):
    def test_picks_errors_and_strips_colour(self):
        log = ["compiling\n", "\x1b[31merror[E0308]: mismatched types\x1b[0m\n", "  --> src/a.rs:3\n", "0 failed\n"]
        self.assertEqual(run_stage.error_lines(log), ["error[E0308]: mismatched types"])

    def test_falls_back_to_the_end(self):
        self.assertEqual(run_stage.error_lines(["a\n", "b\n"]), ["a", "b"])

    def test_a_bare_exit_status_brings_the_lines_before_it(self):
        # devbox's static stage: golangci-lint's own line, then only Go's "exit status 1"
        log = ["==> golangci-lint\n", "internal/pool/pool.go:41:2: directive `//nolint:unconvert` is unused (nolintlint)\n",
               "1 issues:\n", "exit status 1\n", "(command exited with status 1)\n"]
        self.assertEqual(run_stage.error_lines(log), [
            "==> golangci-lint", "internal/pool/pool.go:41:2: directive `//nolint:unconvert` is unused (nolintlint)",
            "1 issues:", "exit status 1"])
        # a real error line is still shown by itself
        self.assertEqual(run_stage.error_lines(["x\n", "error: bad\n", "exit status 1\n"]), ["error: bad", "exit status 1"])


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

    def test_outages_are_one_line_each(self):
        p = {"mode": "ci", "stages": []}
        hub = "Docker Hub refused the image download"
        failed = [{"label": f"systems ({s})", "status": "failed", "outage": hub, "errors": ["docker: unauthorized"]}
                  for s in ("arch", "fedora")]
        failed += [{"label": "restore (arch)", "status": "failed", "outage": "A Linux package mirror failed (mirrors.example.org)"},
                   {"label": "unit", "status": "failed", "failed_command": "cargo test", "errors": ["test x ... FAILED"]}]
        ctx = {"name": "moi", "where": "#4", "title": ""}
        title, body, _, _ = report.message(p, ctx, "failed", failed, [], failed)
        self.assertEqual(title, f"moi · #4 · CI failed: {hub} +2")
        self.assertEqual(body.splitlines(), [
            f"✗ {hub} (2 jobs), not the code:", "   systems (arch), systems (fedora)",
            "✗ A Linux package mirror failed (mirrors.example.org) (1 job), not the code:", "   restore (arch)",
            "✗ unit  ›  cargo test", "   test x ... FAILED"])
        with tempfile.NamedTemporaryFile("r", suffix=".md") as fh, mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": fh.name}):
            passed = [{"label": "e2e", "status": "passed", "outages": [hub]}]
            report.write_summary(p, failed + passed, "failed", failed, [])
            text = fh.read()
        self.assertIn(f"### 🌐 {hub} (2 jobs)", text)
        self.assertIn("- systems (arch): `docker: unauthorized`", text)
        self.assertIn(f"- e2e: {hub}", text)
        self.assertIn("### ❌ unit", text)

    def test_every_failed_test_of_the_run_in_one_place(self):
        t = lambda n, r: {"name": n, "where": "", "repro": r, "lines": ["boom"]}
        failed = [{"label": "unit", "status": "failed", "failed_command": "cargo test",
                   "failed_tests": [t("a", "cargo test --test x -- --exact a"), t("b", "cargo test --test y -- --exact b")],
                   "errors": ["✗ a"]},
                  {"label": "go", "status": "failed", "failed_command": "go test ./...",
                   "failed_tests": [t("TestC", "go test -run '^TestC$' ./p")], "errors": ["✗ TestC"]},
                  {"label": "static", "status": "failed", "failed_command": "cargo fmt --check", "errors": ["Diff in x.rs"]}]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            report.annotate_failures(failed)
        text = out.getvalue()
        self.assertTrue(text.startswith("::error title=CI: 3 tests failed in 3 stages::"), text)
        for want in ("a (unit)%0A  $ cargo test --test x -- --exact a", "TestC (go)", "static: $ cargo fmt --check"):
            self.assertIn(want, text)
        _, body, _, _ = report.message({"mode": "ci"}, {"name": "r", "where": "#1", "title": ""}, "failed", failed, [], failed)
        self.assertIn("✗ unit: 2 tests failed\n   a, b", body)
        with tempfile.NamedTemporaryFile("r", suffix=".md") as fh, mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": fh.name}):
            report.write_summary({"mode": "ci"}, failed, "failed", failed, [])
            summary = fh.read()
        self.assertIn("### ❌ 3 failed tests", summary)
        self.assertIn("| unit | b | `cargo test --test y -- --exact b` |", summary)

    def test_flaky_and_release_headlines(self):
        flaky = [{"label": "e2e", "first_errors": ["Error: reset"]}]
        title, body, tags, _ = report.message({"mode": "ci"}, {"name": "a", "where": "main", "title": ""},
                                              "flaky", [], flaky, [{"label": "unit", "status": "passed"}])
        self.assertEqual(title, "a · main · CI passed, 1 flaky")
        self.assertEqual(body, "⚠ e2e passed on retry\n   Error: reset\n✓ unit")
        title, _, _, _ = report.message({"mode": "release", "release": {"tag": "v1.2.0"}},
                                        {"name": "a", "where": "v1.2.0", "title": ""}, "passed", [], [], [])
        self.assertEqual(title, "a · v1.2.0 · Release v1.2.0 published")

class Notify(unittest.TestCase):
    """ntfy answering 429 (seen in three repositories) or refusing: tried again, never fatal."""

    def serve(self, answers: list[tuple[int, dict]]):
        import http.server
        import threading
        got = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                got.append(self.rfile.read(int(self.headers["Content-Length"])).decode())
                code, headers = answers.pop(0) if answers else (200, {})
                self.send_response(code)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.end_headers()

            def log_message(self, *a):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}/topic", got

    def notify(self, url: str) -> tuple[list[float], str]:
        waits: list[float] = []
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"NTFY_URL": url}), mock.patch.object(report, "SLEEP", waits.append), \
                contextlib.redirect_stdout(out):
            report.notify("t", "body", "x", "4", "https://example.com/run")
        return waits, out.getvalue()

    def test_too_many_requests_waits_as_told_and_tries_again(self):
        url, got = self.serve([(429, {"Retry-After": "7"}), (429, {}), (200, {})])
        waits, out = self.notify(url)
        self.assertEqual((len(got), waits), (3, [7.0, 15.0]))
        self.assertIn("Notified ntfy (200, attempt 3)", out)

    def test_a_refusal_is_not_tried_again_and_never_fails(self):
        url, got = self.serve([(403, {})])
        waits, out = self.notify(url)
        self.assertEqual((len(got), waits), (1, []))
        self.assertIn("::warning title=Notification not sent::", out)

    def test_no_network_gives_up_after_a_few_tries(self):
        waits, out = self.notify("http://127.0.0.1:9/unreachable")
        self.assertEqual(waits, [5.0, 15.0, 30.0])
        self.assertIn("::warning title=Notification not sent::", out)

    def test_retry_after_as_a_date_and_capped(self):
        self.assertEqual(report.retry_after("600", 1), 60.0)
        self.assertEqual(report.retry_after("Wed, 21 Oct 2015 07:28:00 GMT", 2), 0.0)  # in the past
        self.assertEqual(report.retry_after("soon", 2), 15.0)


class Cancelled(unittest.TestCase):
    """A run cancelled by a newer push (moi: 15 in 40 minutes) or by hand: no notification, not run
    rather than failed, and the gate still does not pass."""

    def gate(self, plan: dict, results: list[dict], **env) -> tuple[int, str, list]:
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        rdir = Path(d, "results")
        rdir.mkdir()
        for r in results:
            (rdir / f"{r['id']}.json").write_text(json.dumps({"label": r["id"], "stage": r["id"], **r}))
        summary = Path(d, "summary.md")
        sent = []
        environ = {"PLAN_JSON": json.dumps(plan), "CI_RESULTS_DIR": str(rdir), "GITHUB_STEP_SUMMARY": str(summary),
                   "NOTIFY": "all", "NTFY_URL": "http://127.0.0.1:9/never", "CANCELLED": "true", **env}
        with mock.patch.dict(os.environ, environ), mock.patch.object(report, "notify", lambda *a: sent.append(a)), \
                contextlib.redirect_stdout(io.StringIO()):
            code = report.main()
        return code, summary.read_text(), sent

    # What run_stage.py writes before it starts a stage: what a job stopped mid-stage leaves.
    STOPPED = {"status": "failed", "unfinished": True, "errors": ["The job stopped before the stage finished."]}

    def test_cancelled_by_a_newer_push(self):
        # static passed, unit was stopped mid-run, e2e (the next level) never started.
        plan = {"mode": "ci", "stages": ["static", "unit", "e2e"], "level_stages": ["static", "unit", "e2e"]}
        code, summary, sent = self.gate(plan, [{"id": "static", "status": "passed"}, {"id": "unit", **self.STOPPED}],
                                        SCOPE="levels", PR_NUMBER="4")
        self.assertEqual(sent, [])
        self.assertEqual(code, 1)  # ci / required stays not passed: nothing merges on it
        self.assertIn("ci: cancelled", summary)
        self.assertIn("a newer push to the pull request replaced it", summary)
        self.assertIn("| ⏹️ | unit |", summary)
        self.assertIn("| ⏹️ | e2e |", summary)
        self.assertIn("| ✅ | static |", summary)
        self.assertNotIn("❌", summary)

    def test_cancelled_by_hand(self):
        # A deployment cancelled by hand: finish reports, the other jobs' conclusions are the cancel's.
        plan = {"mode": "deploy", "stages": ["build", "deploy"]}
        code, summary, sent = self.gate(plan, [{"id": "build", "status": "passed"}, {"id": "deploy", **self.STOPPED}],
                                        EXTRA_JSON=json.dumps({"required": "success", "publish": "skipped"}))
        self.assertEqual((sent, code), ([], 1))
        self.assertIn("deploy: cancelled", summary)
        self.assertIn("cancelled it by hand", summary)
        self.assertIn("| ⏹️ | deploy |", summary)
        self.assertNotIn("❌", summary)

    def test_a_real_failure_before_the_cancel_is_shown_but_not_notified(self):
        plan = {"mode": "ci", "stages": ["unit", "e2e"], "level_stages": ["unit", "e2e"]}
        failed = {"id": "unit", "status": "failed", "attempts": 2, "failed_command": "cargo test",
                  "errors": ["test x ... FAILED"]}
        code, summary, sent = self.gate(plan, [failed], SCOPE="levels")
        self.assertEqual((sent, code), ([], 1))  # the newer run reports
        self.assertIn("ci: cancelled", summary)
        self.assertIn("| ❌ | unit |", summary)
        self.assertIn("$ cargo test", summary)
        self.assertIn("| ⏹️ | e2e |", summary)

    def test_without_the_cancel_the_same_results_still_fail_and_notify(self):
        plan = {"mode": "ci", "stages": ["unit"], "level_stages": ["unit"]}
        code, summary, sent = self.gate(plan, [{"id": "unit", **self.STOPPED}], SCOPE="levels", CANCELLED="false")
        self.assertEqual((code, len(sent)), (1, 1))
        self.assertIn("ci: failed", summary)


if __name__ == "__main__":
    unittest.main()
