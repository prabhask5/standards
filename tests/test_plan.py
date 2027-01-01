"""v2/: the configuration, discovery, the optimizer, the plan and the run record (ARCHITECTURE.md § The plan)."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ci"))
from standards_ci import backends  # noqa: E402
from standards_ci import config  # noqa: E402
from standards_ci import discover  # noqa: E402
from standards_ci import iphone  # noqa: E402
from standards_ci import optimize  # noqa: E402
from standards_ci import plan  # noqa: E402
from standards_ci import record  # noqa: E402
import standards  # noqa: E402  (ci/standards.py)

ROOT = Path(__file__).resolve().parents[1]

TMP = tempfile.TemporaryDirectory(prefix="standards-tests-")
tempfile.tempdir = TMP.name  # what these tests make goes when they end


def repo(files: dict[str, str]) -> Path:
    d = Path(tempfile.mkdtemp())
    for path, text in files.items():
        p = d / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    return d


def problems(text: str, root: Path | None = None) -> list[str]:
    try:
        config.parse(textwrap.dedent(text), root)
    except config.ConfigError as e:
        return e.problems
    return []


class Keys(unittest.TestCase):
    """What a repository may have written goes on being read: one that begins to use a key while it is there cannot be
    planned at all once it has gone, and then nothing of it runs."""

    NOW = {"tests/ci.toml": config.TOP_KEYS, "suite": config.SUITE_KEYS, "suite.nightly": config.NIGHTLY_KEYS, "suite.nightly.first": config.NIGHTLY_FIRST,
           "suite.services": config.KNOWN_SERVICES, "build": config.BUILD_KEYS, "release": config.RELEASE_KEYS, "release.when": config.RELEASE_WHEN,
           "release.packages": config.PACKAGES, "hygiene": config.HYGIENE_KEYS, "hygiene.forbid": config.FORBID_KEYS,
           "iphone": iphone.KEYS, "iphone.launch": iphone.LAUNCH}

    def test_no_key_and_no_value_is_ever_taken_away(self):
        ever = json.loads((ROOT / "tests/keys.json").read_text())
        for where, words in ever.items():
            self.assertEqual(sorted(set(words) - set(self.NOW[where])), [], f"{where}: repositories may have this. Take nothing away from config.py or tests/keys.json")
            self.assertEqual(sorted(set(self.NOW[where]) - set(words)), [], f"{where}: new, so add it to tests/keys.json, where it stays")


class Config(unittest.TestCase):
    def test_the_spec_example_is_accepted(self):
        root = repo({"tests/services.yml": ""})
        self.assertEqual(problems("""
            version = 2
            [suite.integration]
            tests = "tests/*_it.rs"
            services = ["tests/services.yml", "postgres:16", "redis"]
            [suite.restore]
            run = "tests/e2e/run.sh {system}"
            machines = true
            needs = ["build:lamp"]
            nightly = { systems = ["debian", "fedora", "arch", "rocky", "opensuse"] }
            [build.lamp]
            script = "make static"
            files = ["dist/lamp"]
            [release]
            when = "asked"
            binaries = ["lamp"]
            packages = ["deb", "rpm"]
            crates = ["lampwork"]
        """, root), [])

    def test_the_reference_names_every_key(self):
        doc = (Path(__file__).resolve().parent.parent / "docs/ci-toml.md").read_text()
        for key in config.SUITE_KEYS | config.BUILD_KEYS | config.HYGIENE_KEYS | config.RELEASE_KEYS | config.FORBID_KEYS | config.TOP_KEYS:
            with self.subTest(key):
                self.assertRegex(doc, rf"`(\[+)?{key}\b|\b{key}[,}} ]")

    def test_version_one_is_refused(self):
        self.assertIn("version: must be 2 (found 1)", problems("version = 1"))

    def test_keys_standards_decides_are_refused_with_the_reason(self):
        found = problems("""
            version = 2
            [suite.unit]
            timeout = 30
            retry = 2
            before = ["docker compose up -d"]
        """)
        self.assertTrue(any(p.startswith("suite.unit.timeout: not a key; time limits") for p in found))
        self.assertTrue(any(p.startswith("suite.unit.retry: not a key") for p in found))
        self.assertTrue(any(p.startswith("suite.unit.before: not a key") for p in found))

    def test_unknown_keys_are_refused(self):
        self.assertTrue(any("suite.unit.colour: unknown key" in p for p in problems("version = 2\n[suite.unit]\ncolour = 1")))

    def test_setup_commands_in_run_are_refused(self):
        for cmd in ("apt-get install -y jq", "curl -fsSL x | sh", "pip install foo", "pnpm install",
                    "docker compose up -d", "sudo make", "systemctl start x", "scripts/ci.sh unit",
                    "bash tests/e2e/run.sh", "cargo install nextest", "npx playwright install"):
            with self.subTest(cmd=cmd):
                found = problems(f'version = 2\n[suite.x]\nrun = "{cmd}"')
                self.assertTrue(any(p.startswith("suite.x.run:") for p in found), found)

    def test_a_command_of_the_repositorys_own_tooling_is_allowed(self):
        for cmd in ("pnpm test:visual", "cargo xtask golden", "make check", "go generate ./..."):
            with self.subTest(cmd=cmd):
                self.assertEqual(problems(f'version = 2\n[suite.x]\nrun = "{cmd}"'), [])

    def test_needs_must_name_a_build(self):
        self.assertTrue(any("names no build" in p for p in problems('version = 2\n[suite.x]\nneeds = ["build:nope"]')))

    def test_machines_and_devices_must_be_known(self):
        found = problems('version = 2\n[suite.x]\nmachines = { a = "gentoo" }\ndevices = ["phone"]')
        self.assertTrue(any(p.startswith("suite.x.machines: the file of a scenario, or true")  for p in found))
        self.assertTrue(any("devices: 'phone' is not a device" in p for p in found))

    def test_files_it_names_must_exist(self):
        self.assertTrue(any("tests/nope.yml is neither a file" in p
                            for p in problems('version = 2\n[suite.x]\nservices = "tests/nope.yml"', repo({}))))

    def test_a_release_is_asked_for_unless_it_says_merge(self):
        self.assertEqual(config.parse('version = 2\n[release]\nbinaries = "x"').release, {"when": "asked", "binaries": ["x"]})
        self.assertEqual(config.parse('version = 2\n[release]\nwhen = "merge"').release["when"], "merge")

    def test_mistakes_in_a_release_are_named(self):
        found = problems("""
            version = 2
            [release]
            when = "friday"
            binaries = ["x"]
            packages = ["msi"]
            installer = "install.sh"
            files = { "y-{arch}" = "y" }
        """, repo({}))
        for part in ("release.when: 'friday'", "release.packages: 'msi'", "release: install.sh does not exist", "release.files: 'y-{arch}'"):
            self.assertTrue(any(p.startswith(part) for p in found), (part, found))

    def test_every_mistake_is_reported_at_once(self):
        self.assertGreaterEqual(len(problems('version = 2\n[suite.x]\ntimeout = 1\nmachines = { a = "b" }\nrun = "sudo x"')), 3)

    def test_no_file_is_an_empty_configuration(self):
        self.assertEqual(config.load(repo({})).suites, {})


class Discover(unittest.TestCase):
    def names(self, root):
        return [s.name for s in discover.found(root)]

    def test_every_repository_gets_hygiene_secrets_and_sync(self):
        self.assertEqual(self.names(repo({})), ["hygiene", "secrets", "sync"])

    def test_rust(self):
        self.assertEqual(self.names(repo({"Cargo.toml": "[package]\nname='x'"}))[3:], ["rust-lint", "rust-deny", "rust-unit"])

    def test_node_with_vitest_and_playwright(self):
        root = repo({"package.json": json.dumps({"scripts": {"lint": "eslint ."},
                                                 "devDependencies": {"vitest": "5", "@playwright/test": "1"}})})
        found = {s.name: s for s in discover.found(root)}
        self.assertEqual(found["js-unit"].runner, "vitest")
        self.assertEqual(found["e2e"].runner, "playwright")
        self.assertIn("js-lint", found)

    def test_go_python_cmake_docker(self):
        root = repo({"go.mod": "module x", "pyproject.toml": "[tool.pytest]\n", "CMakeLists.txt": "", "Dockerfile": "FROM x"})
        runners = {s.name: s.runner for s in discover.found(root)}
        self.assertEqual(runners["go-unit"], "go")
        self.assertEqual(runners["python-unit"], "pytest")
        self.assertEqual(runners["cmake-unit"], "ctest")
        self.assertEqual(runners["image"], "image")

    def test_a_declared_suite_adds_to_the_one_found(self):
        root = repo({"Cargo.toml": "", "tests/services.yml": "",
                     "tests/ci.toml": 'version = 2\n[suite.rust-unit]\nservices = "tests/services.yml"'})
        s = discover.suites(root, config.load(root))["rust-unit"]
        self.assertEqual((s.runner, s.services, s.declared), ("nextest", ["tests/services.yml"], True))

    def test_a_new_declared_suite_runs_with_the_languages_runner(self):
        root = repo({"go.mod": "", "tests/ci.toml": 'version = 2\n[suite.integration]\ntests = "./it/..."'})
        self.assertEqual(discover.suites(root, config.load(root))["integration"].runner, "go")


class Optimize(unittest.TestCase):
    def hist(self, **durations):
        return {k: optimize.TestHistory(durations=[v]) for k, v in durations.items()}

    def test_jobs_fit_the_target(self):
        h = {f"t{i}": optimize.TestHistory(durations=[60.0]) for i in range(20)}  # 20 minutes of work
        jobs = optimize.split(list(h), h, target_s=300, max_jobs=8)
        self.assertEqual(len(jobs), 5)  # 270 s of room each: four tests per job
        self.assertEqual(sorted(t for j in jobs for t in j), sorted(h))
        for j in jobs:
            self.assertLessEqual(sum(60 for _ in j), 270)

    def test_little_work_is_one_job(self):
        h = self.hist(a=1, b=2, c=3)
        self.assertEqual(len(optimize.split(["a", "b", "c"], h, 300, 8)), 1)

    def test_max_jobs_caps_the_split(self):
        h = {f"t{i}": optimize.TestHistory(durations=[600.0]) for i in range(20)}
        self.assertEqual(len(optimize.split(list(h), h, 300, 8)), 8)

    def test_a_new_test_is_estimated_from_the_suite(self):
        h = self.hist(a=10, b=20, c=30)
        self.assertEqual(optimize.estimate("new", h), 20)
        self.assertEqual(optimize.estimate("new", {}), optimize.DEFAULT_TEST_S)

    def test_units_that_name_their_tests_are_shared_by_what_those_take(self):
        """WebKit takes four times as long as Chromium for the same file, which its number of tests does not say."""
        tests = {f"[{p}] {f}": [f"{f}:{n}@{p}" for n in (3, 9)] for p in ("chromium", "webkit") for f in ("a.ts", "b.ts", "c.ts", "d.ts")}
        h = {t: optimize.TestHistory(durations=[80.0 if "webkit" in t else 20.0]) for some in tests.values() for t in some}
        cost = lambda part: sum(80 if "webkit" in u else 20 for u in part)  # noqa: E731
        parts = optimize.into(sorted(tests), h, 2, tests)
        self.assertEqual([cost(p) for p in parts], [200, 200])
        self.assertEqual(sorted(u for p in parts for u in p), sorted(tests))
        moved = {u: [t.replace(":3@", ":5@") for t in some] for u, some in tests.items()}  # a line was written above it
        self.assertEqual([cost(p) for p in optimize.into(sorted(moved), h, 2, moved)], [200, 200])

    def test_split_is_deterministic(self):
        h = {f"t{i}": optimize.TestHistory(durations=[float(i % 7 + 30)]) for i in range(40)}
        self.assertEqual(optimize.split(list(h), h, 300, 8), optimize.split(list(reversed(list(h))), h, 300, 8))

    def test_no_more_parts_than_can_end_sooner(self):
        h = lambda *s, **k: {f"t{i}": optimize.TestHistory(durations=[x], **k) for i, x in enumerate(s)}
        self.assertEqual(optimize.shards(h(1250.0), 900, 8), 1)  # one test cannot be divided
        self.assertEqual(optimize.shards(h(1000.0, 200.0, 200.0), 900, 8), 2)
        self.assertEqual(optimize.shards(h(*[10.0] * 120), 300, 8), 5)
        self.assertEqual(optimize.shards(h(*[10.0] * 120), 300, 8, work=620), 3)  # two at a time
        self.assertEqual(optimize.shards(h(*[10.0] * 60), 300, 8, work=1300), 5)  # tests that share a name count once in the history
        self.assertEqual(optimize.shards({}, 300, 8), 1)

    def test_likely_failures_go_first(self):
        h = {"a": optimize.TestHistory(), "b": optimize.TestHistory(flaky_recently=True),
             "c": optimize.TestHistory(changed=True), "d": optimize.TestHistory(failed_recently=True)}
        self.assertEqual(optimize.order(["a", "b", "c", "d"], h), ["d", "c", "b", "a"])

    def test_limits_follow_history_with_floors(self):
        h = {"slow": optimize.TestHistory(durations=[50.0] * 99 + [100.0]), "fast": optimize.TestHistory(durations=[0.1])}
        self.assertEqual(optimize.test_limit("slow", h), 150)
        self.assertEqual(optimize.test_limit("fast", h), optimize.TEST_FLOOR_S)
        self.assertEqual(optimize.job_limit(["fast"], h), optimize.JOB_FLOOR_S)


class Plan(unittest.TestCase):
    def test_tiers_by_what_a_suite_needs(self):
        root = repo({"Cargo.toml": "", "tests/s.yml": "",
                     "tests/ci.toml": textwrap.dedent("""
                         version = 2
                         [suite.integration]
                         services = "tests/s.yml"
                         [suite.restore]
                         run = "tests/r.sh {system}"
                         machines = true
                     """)})
        by_tier = {}
        for j in plan.plan(root, "pr")["jobs"]:
            by_tier.setdefault(j["tier"], []).append(j["suite"])
        self.assertEqual(by_tier[1], ["hygiene", "rust-deny", "rust-lint", "rust-unit", "secrets", "sync"])
        self.assertEqual((by_tier[2], by_tier[3]), (["integration"], ["restore"]))

    def test_what_never_passed_says_nothing_of_how_long_a_suite_takes(self):
        root = repo({"tests/ci.toml": 'version = 2\n[suite.long]\nrun = "true"\nservices = "tests/s.yml"\n', "tests/s.yml": ""})
        limit = lambda **h: next(j["limit_s"] for j in plan.plan(root, "main", {"long::true": optimize.TestHistory(**h)}, seconds={"long": 4.0})["jobs"] if j["suite"] == "long")
        self.assertEqual(limit(failed_recently=True), plan.UNKNOWN_LIMIT_S[2])
        self.assertEqual(limit(durations=[3.0]), 2 * optimize.JOB_FLOOR_S)

    def test_a_suite_that_takes_long_is_split_and_a_short_one_is_not(self):
        root = repo({"go.mod": "module x"})
        slow = {f"go-unit::x/p{i}::T": optimize.TestHistory(durations=[60.0]) for i in range(20)}
        ids = lambda h: [j["id"] for j in plan.plan(root, "main", h)["jobs"] if j["suite"] == "go-unit"]
        self.assertEqual(ids(slow), [f"go-unit-{i}of5" for i in range(1, 6)])
        self.assertEqual(ids({"go-unit::x::T": optimize.TestHistory(durations=[3.0])}), ["go-unit"])

    def test_every_part_of_a_split_suite_takes_its_own_and_none_is_left_out(self):
        h = {f"p{i}::T": optimize.TestHistory(durations=[float(i)]) for i in range(9)}
        units = [f"p{i}" for i in range(9)] + ["new"]
        parts = optimize.into(units, h, 3)
        self.assertEqual(sorted(u for p in parts for u in p), sorted(units))
        self.assertLess(max(sum(int(u[1:]) for u in p if u != "new") for p in parts), 15)

    def test_the_system_matrix_runs_whole_outside_prs(self):
        root = repo({"tests/ci.toml": textwrap.dedent("""
            version = 2
            [suite.restore]
            run = "tests/r.sh {system}"
            machines = true
            nightly = { systems = ["debian", "fedora"] }
        """)})
        ids = lambda mode: [j["id"] for j in plan.plan(root, mode)["jobs"] if j["suite"] == "restore"]
        self.assertEqual(ids("pr"), ["restore-debian"])
        self.assertEqual(ids("nightly"), ["restore-debian", "restore-fedora"])

    def test_a_nightly_only_suite_is_not_on_prs(self):
        root = repo({"tests/ci.toml": 'version = 2\n[suite.fuzz-long]\nrun = "make fuzz"\nnightly = true'})
        suites = lambda mode: {j["suite"] for j in plan.plan(root, mode)["jobs"]}
        self.assertNotIn("fuzz-long", suites("pr"))
        self.assertIn("fuzz-long", suites("main"))

    def test_no_release_waits_for_a_mac(self):
        root = repo({"tests/ci.toml": 'version = 2\n[release]\nrun = "make it"\n[suite.lamp]\nrun = "make lamp"\n[suite.mac]\nrun = "make mac"\ndevices = ["mac"]\nnightly = "only"'})
        suites = lambda mode, **more: {j["suite"] for j in plan.plan(root, mode, **more)["jobs"]}
        self.assertIn("lamp", suites("release"))
        self.assertNotIn("mac", suites("release"))
        self.assertIn("mac", suites("nightly"))
        self.assertEqual(suites("one", one="mac"), {"mac"})

    def test_a_release_does_not_wait_for_what_it_is_without(self):
        text = 'version = 2\n[release]\nrun = "make it"\nwithout = [%s]\n[suite.lamp]\nrun = "make lamp"\n[suite.fuzz]\nrun = "make fuzz"'
        root = repo({"tests/ci.toml": text % '"fuzz"'})
        suites = lambda mode: {j["suite"] for j in plan.plan(root, mode)["jobs"]}
        self.assertTrue({"lamp"} <= suites("release") and "fuzz" not in suites("release"))
        for mode in ("pr", "main", "nightly"):
            self.assertIn("fuzz", suites(mode))
        with self.assertRaisesRegex(config.ConfigError, "release.without: no suite is named nope"):
            plan.plan(repo({"tests/ci.toml": text % '"nope"'}), "pr")

    def test_a_suite_of_the_night_has_every_system_there_and_none_before(self):
        root = repo({"tests/ci.toml": 'version = 2\n[suite.server]\nrun = "make {system}"\nnightly = { systems = ["ubuntu", "fedora"], first = "night" }'})
        on = lambda mode, **more: sorted(j["system"] for j in plan.plan(root, mode, **more)["jobs"] if j["suite"] == "server")
        self.assertEqual([on("pr"), on("pr", before_merge=True), on("main")], [[], [], []])
        self.assertEqual([on("nightly"), on("release")], [["fedora", "ubuntu"]] * 2)
        self.assertEqual(on("one", one="server@fedora"), ["fedora"])

    def test_a_nights_numbers_are_compared_with_the_last_green_night(self):
        root = repo({"tests/ci.toml": 'version = 2\n[suite.speed]\nrun = "make speed"\nbudgets = "budgets.toml"\nnightly = "only"', "budgets.toml": "p99_ms = 100\n"})
        out = root / "plan.json"

        def since(mode, runs):
            with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/app"}), mock.patch.object(standards.github, "get", side_effect=runs), \
                    mock.patch.object(standards.merged, "released", return_value=None), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(standards.main(["--root", str(root), "plan", "--mode", mode, "--out", str(out)]), 0)
            return json.loads(out.read_text()).get("since")
        nights = {"schedule": [{"created_at": "2026-01-02T03:00:00Z", "head_sha": "older"}], "workflow_dispatch": [
            {"created_at": "2026-01-03T03:00:00Z", "head_sha": "last", "display_title": "Nightly"}, {"created_at": "2026-01-04T03:00:00Z", "head_sha": "x", "display_title": "One suite, speed"}]}
        self.assertEqual(since("nightly", lambda path, **q: {"workflow_runs": nights[q["event"]]}), "last")
        self.assertIsNone(since("nightly", lambda path, **q: {"workflow_runs": []}))
        self.assertIsNone(since("nightly", standards.github.Error(502, "no")))

    def test_what_main_runs_is_run_before_the_merge_where_the_owner_says_so(self):
        cfg = config.parse('version = 2\n[suite.a]\nrun = "x"\nnightly = true\n[suite.b]\nrun = "x"\nnightly = "only"\n'
                           '[suite.c]\nrun = "x {system}"\nnightly = { systems = ["a", "b"], first = "main" }\n').suites
        self.assertEqual([plan.runs_in(cfg[n], "pr", True) for n in "abc"], [True, False, True])
        self.assertEqual([plan.runs_in(cfg[n], "pr") for n in "abc"], [False, False, False])
        root = repo({"tests/ci.toml": 'version = 2\n[suite.slow]\nrun = "python3 a.py"\nnightly = true\n', "a.py": ""})
        self.assertIn("slow", [j["suite"] for j in plan.plan(root, "pr", changed=["a.py"], before_merge=True)["jobs"]])
        self.assertIn("slow", plan.plan(root, "pr", changed=["README.md"], before_merge=True)["not_touched"])

    def test_a_pull_request_runs_only_what_its_files_can_affect(self):
        root = repo({"go.mod": "module x", "Dockerfile": "FROM scratch", "ext/package.json": '{"scripts": {"lint": "x"}, "devDependencies": {"vitest": "5"}}',
                     "ext/package-lock.json": "{}", "Cargo.toml": "", "Cargo.lock": ""})
        ran = lambda changed, mode="pr": {j["suite"] for j in plan.plan(root, mode, changed=changed)["jobs"]}
        always = {"hygiene", "secrets", "sync", "js-lint-ext"}
        self.assertEqual(ran(["README.md", "docs/a.md"]), always)
        self.assertEqual(ran(["ext/src/a.ts"]), always | {"js-unit-ext", "image"})
        self.assertEqual(ran(["main.go"]), always | {"go-lint", "go-unit", "rust-lint", "rust-unit", "image"})
        self.assertIn("rust-deny", ran(["Cargo.lock"]))
        everything = ran(None)
        self.assertEqual(ran(["tests/ci.toml"]), everything)
        self.assertEqual(ran(["README.md"], "main"), everything)


SERVER = {"default": "github", "self-hosted": {"labels": ["self-hosted", "standards"], "jobs": 6},
          "prefer": {"machines": "self-hosted"}}


class OneSuite(unittest.TestCase):
    ROOT = {"tests/ci.toml": """
        version = 2
        [suite.whole]
        run = "tests/whole.py {system}"
        nightly = { systems = ["ubuntu", "fedora"], first = "main" }
        [suite.fuzz]
        run = "tests/fuzz.py"
        nightly = "only"
        """}

    def test_it_runs_whatever_its_night_says_and_alone(self):
        root = repo(self.ROOT)
        self.assertEqual([j["id"] for j in plan.plan(root, "one", one="fuzz")["jobs"]], ["fuzz"])
        self.assertEqual(sorted(j["id"] for j in plan.plan(root, "one", one="fuzz,whole")["jobs"]), ["fuzz", "whole-ubuntu"])
        self.assertEqual([j["id"] for j in plan.plan(root, "one", one="whole")["jobs"]], ["whole-ubuntu"])
        self.assertEqual([j["id"] for j in plan.plan(root, "one", one="whole@fedora")["jobs"]], ["whole-fedora"])

    def test_some_of_its_tests_are_one_job(self):
        job, = plan.plan(repo(self.ROOT), "one", one="fuzz", only=["a", "b"])["jobs"]
        self.assertEqual((job["only"], job["shard"]), (["a", "b"], [1, 1]))

    def test_what_is_not_there_is_named(self):
        for one, said in (("nothing", "no suite is named nothing"), ("fuzz,nothing", "no suite is named nothing"), ("whole@arch", "whole does not run on arch"), ("fuzz@arch", "fuzz does not run on arch")):
            with self.assertRaises(config.ConfigError) as e:
                plan.plan(repo(self.ROOT), "one", one=one)
            self.assertIn(said, str(e.exception))


class Backends(unittest.TestCase):
    def root(self):
        return repo({"Cargo.toml": "", "tests/ci.toml": textwrap.dedent("""
            version = 2
            [suite.restore]
            run = "tests/r.sh {system}"
            machines = true
            [suite.ios]
            run = "make ios"
            devices = ["mac"]
        """)})

    def jobs(self, **kw):
        return {j["suite"]: j for j in plan.plan(self.root(), "pr", **kw)["jobs"]}

    def test_without_settings_every_job_is_on_github_hosted_runners(self):
        jobs = self.jobs()
        self.assertTrue(all(j["backend"] == "github" for j in jobs.values()))
        self.assertEqual(jobs["rust-unit"]["runs_on"], ["ubuntu-24.04"])
        self.assertEqual(jobs["ios"]["runs_on"], ["xcode-27"])

    def test_a_preferred_need_goes_to_the_server_and_the_rest_stays_hosted(self):
        jobs = self.jobs(backends=SERVER)
        self.assertEqual((jobs["restore"]["backend"], jobs["restore"]["runs_on"]), ("self-hosted", ["self-hosted", "standards"]))
        self.assertEqual(jobs["rust-unit"]["backend"], "github")

    def test_every_job_can_go_to_the_server(self):
        jobs = self.jobs(backends={**SERVER, "default": "self-hosted"})
        self.assertEqual(jobs["rust-unit"]["backend"], "self-hosted")
        self.assertEqual(jobs["ios"]["backend"], "github")  # a Mac is GitHub's

    def test_untrusted_code_never_reaches_the_server(self):
        jobs = self.jobs(backends={**SERVER, "default": "self-hosted"}, trusted=False)
        self.assertTrue(all(j["backend"] == "github" for j in jobs.values()))

    def test_every_job_can_spill_to_github(self):
        jobs = self.jobs(backends=SERVER)
        self.assertEqual(jobs["restore"]["fallback"], ["ubuntu-24.04"])

    def test_the_servers_capacity_is_in_the_plan(self):
        self.assertEqual(plan.plan(self.root(), "pr", backends=SERVER)["capacity"], {"self-hosted": 6})

    def test_mistakes_in_the_settings_are_refused(self):
        for bad in ({"default": "aws"}, {"default": "self-hosted"}, {"self-hosted": {"labels": [], "jobs": 0}},
                    {"prefer": {"gpu": "github"}}, {"runners": 3}):
            with self.subTest(bad=bad):
                with self.assertRaises(backends.BackendError):
                    backends.load(bad)


class Record(unittest.TestCase):
    def run_record(self, tests=(), steps=()):
        return {"version": 1, "repository": "atlas", "run_id": "1", "commit": "abc", "ref": "refs/pull/1",
                "mode": "pr", "started": "2026-12-23T00:00:00Z", "ended": "2026-12-23T00:05:00Z",
                "outcome": "passed", "jobs": [{"id": "rust-unit", "suite": "rust-unit", "tier": 1,
                                               "runner_seconds": 120, "queue_seconds": 3,
                                               "tests": list(tests), "steps": list(steps)}]}

    def test_a_good_record_validates(self):
        r = self.run_record([{"name": "a", "seconds": 0.5, "verdict": "passed", "attempts": 1}],
                            [{"name": "services", "owner": "standards", "seconds": 4, "ok": True}])
        self.assertEqual(record.validate(r), [])

    def test_mistakes_are_named(self):
        r = self.run_record([{"name": "a", "seconds": "x", "verdict": "maybe", "attempts": 1}],
                            [{"name": "s", "owner": "someone", "seconds": 1, "ok": True}])
        found = record.validate(r)
        self.assertIn("jobs[0].tests[0].seconds: wrong type", found)
        self.assertTrue(any("verdict: 'maybe'" in p for p in found))
        self.assertTrue(any("owner: 'someone'" in p for p in found))

    def test_a_failed_test_is_the_repositorys(self):
        r = self.run_record([{"name": "a", "seconds": 1, "verdict": "failed", "attempts": 2}],
                            [{"name": "gateway", "owner": "standards", "seconds": 1, "ok": False}])
        self.assertEqual(record.outcome(r), "failed")

    def test_a_framework_failure_alone_is_pending_never_failed(self):
        r = self.run_record([{"name": "a", "seconds": 1, "verdict": "passed", "attempts": 1}],
                            [{"name": "machines", "owner": "standards", "seconds": 1, "ok": False}])
        self.assertEqual(record.outcome(r), "pending")

    def test_flaky_and_quarantined_pass(self):
        r = self.run_record([{"name": "a", "seconds": 1, "verdict": "flaky", "attempts": 2},
                             {"name": "b", "seconds": 1, "verdict": "quarantined", "attempts": 1}])
        self.assertEqual(record.outcome(r), "passed")


class Cli(unittest.TestCase):
    def call(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = standards.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_suites_are_listed(self):
        code, out, _ = self.call("--root", str(repo({"go.mod": ""})), "suites")
        self.assertEqual(code, 0)
        self.assertIn("go-unit", out)

    def test_mistakes_are_annotated(self):
        code, _, err = self.call("--root", str(repo({"tests/ci.toml": 'version = 2\n[suite.x]\nrun = "sudo x"'})), "suites")
        self.assertEqual(code, 2)
        self.assertIn("::error file=tests/ci.toml::suite.x.run:", err)

    def test_plan_reads_backends_from_standard_toml(self):
        std = repo({"standard.toml": '[ci.backends]\ndefault = "self-hosted"\nself-hosted = { labels = ["standards"], jobs = 2 }\n'})
        code, out, _ = self.call("--root", str(repo({})), "plan", "--mode", "pr", "--standard", str(std / "standard.toml"))
        self.assertEqual(code, 0)
        self.assertEqual({j["backend"] for j in json.loads(out)["jobs"]}, {"self-hosted"})
        code, out, _ = self.call("--root", str(repo({})), "plan", "--mode", "pr", "--standard", str(std / "standard.toml"), "--untrusted")
        self.assertEqual({j["backend"] for j in json.loads(out)["jobs"]}, {"github"})

    def brought(self, *, mode="pr", ci="new", more=None, before="success", event="push", release=None):
        """The suites of a change that brings standards' own workflow, as `ci` has it."""
        std = repo({"standard.toml": '[files]\n"templates/ci.yml" = ".github/workflows/ci.yml"\n', "templates/ci.yml": "new"})
        root = repo({".github/workflows/ci.yml": "old", "tests/test_a.py": "import unittest", "a.py": "1"})
        git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], cwd=root, check=True, capture_output=True, text=True).stdout.strip()  # noqa: E731
        git("init", "-q")
        git("add", "-A")
        git("commit", "-qm", "first")
        first = git("rev-parse", "HEAD")
        for path, text in {".github/workflows/ci.yml": ci, **(more or {})}.items():
            (root / path).write_text(text)
        git("commit", "-qam", "second")
        asked = []

        def get(path, **q):
            asked.append(q.get("head_sha"))
            return {"workflow_runs": [{"conclusion": before, "event": "push", "display_title": "CI"}]}
        with mock.patch.dict(os.environ, {"STANDARDS_BASE": first if mode == "pr" else "", "GITHUB_EVENT_NAME": event, "GITHUB_REPOSITORY": "o/r"}), \
                mock.patch.object(standards.github, "get", get), mock.patch.object(standards.release, "wanted", return_value=release):
            code, out, err = self.call("--root", str(root), "plan", "--mode", mode, "--standard", str(std / "standard.toml"))
        self.assertEqual(code, 0, err)
        self.assertLessEqual(set(asked), {first})
        suites = {j["suite"] for j in json.loads(out[out.index("{\n"):])["jobs"]}  # (a release is said in front of it)
        self.assertIn("hygiene", suites)
        return any("python" in s for s in suites)

    def test_what_standards_brings_is_not_tried_again_in_every_repository(self):
        self.assertFalse(self.brought())
        self.assertFalse(self.brought(mode="main"))
        self.assertTrue(self.brought(ci="another"), "a version of it that was not tried")
        self.assertTrue(self.brought(more={"a.py": "2"}), "something of the repository's too")

    def test_main_leaves_nothing_untested_behind_it(self):
        self.assertTrue(self.brought(mode="main", before="cancelled"), "GitHub dropped the run of the merge before")
        self.assertTrue(self.brought(mode="main", event="workflow_dispatch"), "started by hand, for all of it")
        self.assertTrue(self.brought(mode="main", release={"tag": "v1.0.0", "last": "", "version": "1.0.0"}), "what is released is tested")

    def test_a_pull_request_is_compared_with_main_as_it_is_now(self):
        """GitHub names the base the pull request was opened on. What others merged since is not its change."""
        said = (ROOT / ".github/workflows/standards.yml").read_text()
        line = next(x.strip() for x in said.splitlines() if "export STANDARDS_BASE=" in x)
        root = repo({"a": "1", "b": "1"})
        git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], cwd=root, check=True, capture_output=True, text=True).stdout.strip()  # noqa: E731
        git("init", "-q", "-b", "main")
        git("add", "-A")
        git("commit", "-qm", "first")
        old = git("rev-parse", "HEAD")
        git("checkout", "-qb", "change")
        (root / "a").write_text("2")
        git("commit", "-qam", "the change")
        git("checkout", "-q", "main")
        (root / "b").write_text("2")
        git("commit", "-qam", "somebody else's")
        now = git("rev-parse", "HEAD")
        git("merge", "-q", "--no-ff", "-m", "as GitHub merges it", "change")
        got = subprocess.run(["bash", "-c", f'{line}\necho "$STANDARDS_BASE"'], cwd=root, env={**os.environ, "BASE": old}, capture_output=True, text=True).stdout.strip()
        self.assertEqual((got, git("diff", "--name-only", got)), (now, "a"))

    def test_plan_annotates_bad_backend_settings(self):
        std = repo({"standard.toml": '[ci.backends]\ndefault = "aws"\n'})
        code, _, err = self.call("--root", str(repo({})), "plan", "--mode", "pr", "--standard", str(std / "standard.toml"))
        self.assertEqual(code, 2)
        self.assertIn("::error file=standard.toml::ci.backends.default", err)

    def test_plan_prints_json(self):
        code, out, _ = self.call("--root", str(repo({})), "plan", "--mode", "pr")
        self.assertEqual((code, json.loads(out)["version"]), (0, 2))


if __name__ == "__main__":
    unittest.main()
