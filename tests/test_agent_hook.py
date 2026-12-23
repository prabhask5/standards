"""agents/hooks/tests-stay-in-ci.py, the agent kit's hook, given commands as Claude Code gives them."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "agents/hooks/tests-stay-in-ci.py"

REFUSED = [
    "standards run python-unit",
    "~/x/agents/bin/standards run js-unit --limit 50",
    "scripts/ci.sh", "./scripts/ci.sh static go", "bash scripts/ci.sh unit", "cd web && ../scripts/ci.sh",
    "scripts/ci.sh 2>&1 | tail -50",
    "cargo test", "cargo test --workspace", "cargo +nightly test -p devbox-core", "cargo test --test setup",
    "cargo test some_filter", "cargo nextest run", "MOI_UPDATE_GOLDEN=1 cargo test --test cli",
    "cargo fmt --all && cargo test", "cargo build; cargo test > out.txt 2>&1", "cargo test &> out.txt",
    "go test ./...", "go test -race ./internal/gateway",
    "pnpm test", "pnpm -C web test", "pnpm --filter @x/web run test:db", "npm test", "npm run test:unit", "yarn test",
    "pnpm test:e2e --project=desktop", "pnpm vitest run", "npx vitest run tests/x.test.ts", "pnpm exec playwright test",
    "npx playwright test tests/x.spec.ts", "npx playwright test -g 'one' --repeat-each=20", "pnpm turbo run test",
    "node --test tests/", "pytest", "pytest tests/test_x.py", "python3 -m pytest -q", "uv run pytest -x",
    "python3 -m unittest discover -s tests -v", "python3 -m unittest tests.test_x", "python3 tests/test_x.py",
    "ctest --preset dev", "cmake --preset dev && cmake --build --preset dev && ctest --preset dev", "make test",
    "timeout 600 cargo test", "env CI=1 pnpm test", "time cargo test", "bash -c 'cd x && cargo test'",
    "for i in 1 2 3; do cargo test; done", "echo start # don't worry\ncargo test", "out=$(cargo test)",
    "cargo \\\n  test", "mise exec -- pnpm test", "some-runner --flag -- cargo test",
]

ALLOWED = [
    "standards check --cover",
    "standards run python-unit tests.test_a.A.test_b",
    "standards wait",
    "standards suites",
    "cargo test -p devbox-core --test setup the_plan -- --exact", "cargo test --no-run", "cargo build", "cargo clippy",
    "cargo nextest run -E 'test(=setup::one)'", "go test ./internal/gateway -run '^TestWake$'", "go vet ./...",
    'pnpm vitest run tests/x.test.ts -t "exact name"', 'pnpm playwright test tests/x.spec.ts -g "exact name"',
    'npm test -- tests/x.test.ts -t "one"', "npx playwright install chromium", "pnpm lint", "pnpm dev",
    "node --test --test-name-pattern='one' tests/x.test.mjs", "pytest tests/test_x.py::test_name",
    "pytest tests/test_x.py::TestA::test_name", "python3 -m unittest tests.test_x.TestClass.test_name",
    "python3 -m unittest tests.test_x.TestClass.test_name 2>&1 | tail -30", "pytest tests/t.py::test_a > out.txt",
    "ctest --preset dev -R '^Dds.Loopback$'", "OWNER_ASKED=1 cargo test", "cd x && OWNER_ASKED=1 scripts/ci.sh",
    "git push -u origin branch", "gh pr checks --watch", "cat scripts/ci.sh", "bash -n scripts/ci.sh", "grep -rn 'cargo test' .",
    'git commit -m "Run cargo test; in CI && pnpm test"', "cat > docs/x.md <<'EOF'\ncargo test\nscripts/ci.sh\nEOF",
    "ls tests && test -f x", "echo 'unclosed", "", "mise exec -- pnpm dev", "git checkout -- tests/x.py",
    "scripts/e2e.sh", "tests/live/web.sh",
]


# A repository's tests/ci.toml: the scripts its stages run are refused, except those [quick] runs too.
CI_TOML = """
version = 1
[quick]
run = ["scripts/lint.sh"]
[[stage]]
name = "static"
run = ["scripts/lint.sh", "~/.local/bin/actionlint", "./node_modules/.bin/eslint ."]
[[stage]]
name = "e2e"
run = "FOO=1 scripts/e2e.sh --all"
[[stage]]
name = "live"
matrix = { what = ["web", "android"] }
run = 'LIVE_OUT="$PWD/live" bash tests/live/{matrix.what}.sh'
[[stage]]
name = "build"
run = "if [[ -n ${X:-} ]]; then exit 0; fi; pnpm build"
"""


class Hook(unittest.TestCase):
    def setUp(self):
        # A repository without tests/ci.toml, so only the hook's own rules apply.
        self.repo = tempfile.TemporaryDirectory()
        Path(self.repo.name, ".git").mkdir()
        self.addCleanup(self.repo.cleanup)

    def ask(self, stdin):
        return subprocess.run([str(HOOK)], input=stdin, capture_output=True, text=True, cwd=self.repo.name)

    def call(self, command, cwd=None):
        return self.ask(json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": cwd or self.repo.name,
                                    "tool_input": {"command": command}}))

    def test_the_scripts_of_the_repositorys_stages_are_refused(self):
        Path(self.repo.name, "tests").mkdir()
        Path(self.repo.name, "tests/ci.toml").write_text(CI_TOML)
        Path(self.repo.name, "web").mkdir()
        for cwd in (self.repo.name, str(Path(self.repo.name, "web"))):   # found from a folder below, too
            for command in ("scripts/e2e.sh", "./scripts/e2e.sh --all", "bash tests/live/web.sh", "tests/live/android.sh",
                            "cd .. && scripts/e2e.sh", "../scripts/e2e.sh", "/abs/repo/scripts/e2e.sh"):
                with self.subTest(command=command, cwd=cwd):
                    self.assertEqual(self.call(command, cwd).returncode, 2)
        for command in ("scripts/lint.sh", "actionlint", "eslint .", "pnpm build", "exit 0", "scripts/other.sh",
                        "dev/e2e.sh", "e2e.sh", "tests/live/web/x.sh",
                        'scripts/e2e.sh -g "one"', "cat scripts/e2e.sh"):
            with self.subTest(command=command):
                self.assertEqual(self.call(command).returncode, 0)

    def test_a_broken_ci_toml_leaves_the_rest_working(self):
        Path(self.repo.name, "tests").mkdir()
        Path(self.repo.name, "tests/ci.toml").write_text("this is [not toml")
        self.assertEqual(self.call("cargo test").returncode, 2)
        self.assertEqual(self.call("scripts/e2e.sh").returncode, 0)

    def test_suites_are_refused(self):
        for command in REFUSED:
            with self.subTest(command=command):
                ran = self.call(command)
                self.assertEqual(ran.returncode, 2)
                self.assertIn("the pull request runs those", ran.stderr)

    def test_one_test_and_everything_else_is_let_through(self):
        for command in ALLOWED:
            with self.subTest(command=command):
                ran = self.call(command)
                self.assertEqual((ran.returncode, ran.stdout, ran.stderr), (0, "", ""))

    def test_what_it_does_not_understand_is_not_its_business(self):
        for stdin in ("", "not json", "{}", '{"tool_input": {"file_path": "x"}}', '{"tool_input": {"command": 1}}'):
            with self.subTest(stdin=stdin):
                self.assertEqual(self.ask(stdin).returncode, 0)


if __name__ == "__main__":
    unittest.main()
