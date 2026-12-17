"""plan.py: configuration, autodetection, matrices, levels, the sync check, releases."""

import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ci"))
import plan  # noqa: E402


def repo(files: dict[str, str]) -> Path:
    d = Path(tempfile.mkdtemp())
    for path, text in files.items():
        p = d / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    subprocess.run(["git", "init", "-q"], cwd=d, check=True)
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    return d


def labels(p: dict) -> list[list[str]]:
    return [[j["label"] for j in lvl["include"]] for lvl in p["levels"]]


class Globs(unittest.TestCase):
    def test_double_star_crosses_directories(self):
        self.assertTrue(plan.matches("tests/a/b/c.test.ts", ["tests/**/*.test.ts"]))
        self.assertTrue(plan.matches("tests/c.test.ts", ["tests/**/*.test.ts"]))
        self.assertFalse(plan.matches("src/c.test.ts", ["tests/**/*.test.ts"]))

    def test_single_star_does_not(self):
        self.assertFalse(plan.matches("tests/a/b.rs", ["tests/*.rs"]))

    def test_braces(self):
        self.assertTrue(plan.matches("tests/x.spec.ts", ["tests/**/*.{test,spec}.*"]))


class Detect(unittest.TestCase):
    def test_rust(self):
        p = plan.plan(repo({"Cargo.toml": "[package]\nname='x'\nversion='0.1.0'\n", "tests/a.rs": ""}), "ci", event="pull_request")
        self.assertEqual(labels(p)[0], ["static", "rust"])
        self.assertTrue(p["autodetected"])
        self.assertIn("cargo fmt --all --check", p["quick"])

    def test_pnpm_scripts(self):
        pkg = json.dumps({"packageManager": "pnpm@10", "scripts": {"lint": "x", "typecheck": "x", "test": "x"}})
        p = plan.plan(repo({"package.json": pkg, "pnpm-lock.yaml": "", "Dockerfile": "FROM x"}), "ci", event="push")
        self.assertEqual(labels(p)[0], ["static", "test", "docker"])
        static = p["levels"][0]["include"][0]
        # the install is setup; each check runs and reports even when one before it failed
        self.assertEqual(static["before"], ["pnpm install --frozen-lockfile"])
        self.assertEqual(static["run"], ["pnpm lint", "pnpm typecheck"])
        self.assertTrue(static["keep-going"])
        self.assertEqual(static["setup"], ["node", "pnpm"])
        self.assertEqual(p["quick"], ["pnpm lint", "pnpm typecheck"])

    def test_a_test_binary_of_several_files_must_be_covered(self):
        cfg = 'version = 1\n[[stage]]\nname = "unit"\nrun = "cargo test"\ncovers = ["tests/*.rs"]\n'
        files = {"tests/ci.toml": cfg, "Cargo.toml": "", "tests/a.rs": "", "tests/suite/main.rs": "", "tests/suite/b.rs": ""}
        p = plan.plan(repo(files), "ci", event="push")
        self.assertEqual([s["file"] for s in p["sync"]], ["tests/suite/main.rs"])
        files["tests/ci.toml"] = cfg.replace('["tests/*.rs"]', '["tests/*.rs", "tests/suite/*.rs"]')
        self.assertEqual(plan.plan(repo(files), "ci", event="push")["sync"], [])

    def test_cache_paths(self):
        cfg = 'version = 1\n[defaults]\ncache = "build/.ccache"\n[[stage]]\nname = "unit"\nrun = "make test"\n'
        p = plan.plan(repo({"tests/ci.toml": cfg}), "ci", event="push")
        job = p["levels"][0]["include"][0]
        self.assertEqual((job["cache"], job["cache_text"]), (["build/.ccache"], "build/.ccache"))
        for bad in ("/root/.cache", "../elsewhere"):
            with self.assertRaises(plan.PlanError):
                plan.plan(repo({"tests/ci.toml": cfg.replace("build/.ccache", bad)}), "ci", event="push")

    def test_services(self):
        cfg = ('version = 1\n[[stage]]\nname = "e2e"\nrun = "make e2e"\n'
               'services = "dev/stack/compose.yml"\n')
        files = {"tests/ci.toml": cfg, "dev/stack/compose.yml": "services: {}\n"}
        job = plan.plan(repo(files), "ci", event="push")["levels"][0]["include"][0]
        self.assertEqual(job["services"], ["dev/stack/compose.yml"])
        for bad in ("/etc/compose.yml", "../compose.yml"):
            with self.assertRaises(plan.PlanError):
                plan.plan(repo({**files, "tests/ci.toml": cfg.replace("dev/stack/compose.yml", bad)}), "ci", event="push")
        # a file that is not there is a mistake in the configuration, said before anything runs
        with self.assertRaises(plan.PlanError):
            plan.plan(repo({"tests/ci.toml": cfg}), "ci", event="push")

    def test_nothing_to_run(self):
        p = plan.plan(repo({"README.md": "x"}), "ci", event="push")
        self.assertTrue(p["skip"])


CONFIG = """
version = 1
[defaults]
setup = ["rust"]
[quick]
run = "cargo fmt --check"
[[stage]]
name = "static"
run = "scripts/ci.sh static"
retry = 0
[[stage]]
name = "unit"
run = "cargo test"
covers = ["tests/*.rs"]
[[stage]]
name = "build"
matrix = { include = [{ arch = "amd64", runner = "ubuntu-24.04" }, { arch = "arm64", runner = "ubuntu-24.04-arm" }] }
runs-on = "{matrix.runner}"
run = "scripts/build.sh {matrix.arch}"
upload = { name = "bin-{matrix.arch}", path = "bin/*" }
[[stage]]
name = "e2e"
needs = ["build"]
download = ["bin-amd64"]
run = "tests/e2e/run.sh"
covers = ["tests/e2e/**/*.sh"]
paths = ["tests/e2e/**"]
on = ["nightly"]
[[stage]]
name = "publish"
on = ["release"]
run = "cargo publish"
secrets = ["CARGO_REGISTRY_TOKEN"]
environment = "crates-io"
[[release]]
tag = "v*"
version-from = "Cargo.toml"
stages = ["static", "build"]
artifacts = ["bin-amd64", "bin-arm64"]
assets = ["*"]
after = ["publish"]
"""

FILES = {"tests/ci.toml": CONFIG, "tests/a.rs": "", "tests/e2e/run.sh": "", "tests/e2e/x/case.sh": "",
         "Cargo.toml": "[package]\nname='x'\nversion='1.2.0'\n"}


class Configured(unittest.TestCase):
    def test_pull_request(self):
        p = plan.plan(repo(FILES), "ci", event="pull_request")
        self.assertEqual(labels(p)[0], ["static", "unit", "build (amd64, ubuntu-24.04)", "build (arm64, ubuntu-24.04-arm)"])
        build = p["levels"][0]["include"][3]
        self.assertEqual(build["runs-on"], "ubuntu-24.04-arm")
        self.assertEqual(build["run"], ["scripts/build.sh arm64"])
        self.assertEqual(build["upload"][0]["name"], "bin-arm64")
        self.assertEqual(build["env"]["MATRIX_ARCH"], "arm64")
        self.assertEqual(p["quick"], ["cargo fmt --check"])
        self.assertEqual(p["sync"], [])

    def test_paths_bring_in_a_nightly_stage_on_a_pull_request(self):
        p = plan.plan(repo(FILES), "ci", event="pull_request", changed=["tests/e2e/run.sh"])
        self.assertEqual(labels(p)[1], ["e2e"])
        p = plan.plan(repo(FILES), "ci", event="pull_request", changed=["src/lib.rs"])
        self.assertEqual(labels(p)[1], [])

    def test_nightly(self):
        p = plan.plan(repo(FILES), "nightly")
        self.assertEqual(labels(p)[0], ["e2e"])  # its need is not part of this run

    def test_release(self):
        p = plan.plan(repo(FILES), "release", ref="refs/tags/v1.2.0")
        self.assertEqual([j["name"] for lvl in p["levels"] for j in lvl["include"]], ["static", "build", "build"])
        self.assertEqual([j["name"] for j in p["post"]["include"]], ["publish"])
        self.assertEqual(p["release"]["tag"], "v1.2.0")
        self.assertTrue(p["release"]["latest"])
        self.assertFalse(p["release"]["prerelease"])

    def test_release_candidate_is_a_prerelease(self):
        p = plan.plan(repo(FILES), "release", ref="refs/tags/v1.2.0-rc.1")
        self.assertTrue(p["release"]["prerelease"])
        self.assertFalse(p["release"]["latest"])

    def test_release_tag_must_match_the_version(self):
        with self.assertRaisesRegex(plan.PlanError, "does not match version 1.2.0"):
            plan.plan(repo(FILES), "release", ref="refs/tags/v1.3.0")

    def test_release_options(self):
        files = dict(FILES)
        files["tests/ci.toml"] = CONFIG + """
[[release]]
tag = "ssh-v*"
stages = ["static"]
title = "client {version}"
notes = "The client on its own."
latest = false
images = [{ name = "gateway", build-args = { VERSION = "{version}", TAG = "{tag}" } }]
[[release]]
tag = "crates-v*"
stages = ["static"]
after = ["publish"]
github-release = false
"""
        p = plan.plan(repo(files), "release", ref="refs/tags/ssh-v0.2.0")
        r = p["release"]
        self.assertEqual((r["version"], r["title"], r["notes"], r["latest"]), ("0.2.0", "client {version}", "The client on its own.", False))
        self.assertTrue(r["github-release"])
        self.assertEqual(r["images"][0]["build-args"], {"VERSION": "0.2.0", "TAG": "ssh-v0.2.0"})
        p = plan.plan(repo(files), "release", ref="refs/tags/crates-v1.2.0")
        self.assertFalse(p["release"]["github-release"])
        self.assertEqual([j["name"] for j in p["post"]["include"]], ["publish"])
        # The main channel keeps its defaults.
        r = plan.plan(repo(files), "release", ref="refs/tags/v1.2.0")["release"]
        self.assertEqual((r["version"], r["github-release"], r["images"]), ("1.2.0", True, []))

    def test_unmatched_tag_is_skipped(self):
        p = plan.plan(repo(FILES), "release", ref="refs/tags/docs-1")
        self.assertIn("no [[release]]", p["skip"])


class Sync(unittest.TestCase):
    def test_uncovered_stray_and_dead_globs(self):
        files = dict(FILES)
        files["tests/new_test.py"] = ""
        files["src/helper.test.ts"] = ""
        files["tests/ci.toml"] = CONFIG.replace('covers = ["tests/*.rs"]', 'covers = ["tests/*.rs", "tests/gone/**"]')
        p = plan.plan(repo(files), "ci", event="push")
        msgs = {s["file"]: s["message"] for s in p["sync"]}
        self.assertIn("No CI stage runs this test", msgs["tests/new_test.py"])
        self.assertIn("outside tests/", msgs["src/helper.test.ts"])
        self.assertIn("tests/gone/**", msgs["tests/ci.toml"])

    def test_allowed_outside(self):
        files = dict(FILES)
        files["internal/x_test.go"] = ""
        files["tests/ci.toml"] = CONFIG + '\n[sync]\nallow-outside = ["internal/**"]\n'
        self.assertEqual(plan.plan(repo(files), "ci", event="push")["sync"], [])


class Errors(unittest.TestCase):
    def bad(self, extra: str, pattern: str):
        with self.assertRaisesRegex(plan.PlanError, pattern):
            plan.plan(repo({"tests/ci.toml": "version = 1\n" + extra}), "ci", event="push")

    def test_unknown_key(self):
        self.bad('[[stage]]\nname = "a"\nrun = "x"\ncommand = "y"\n', "unknown key")

    def test_unknown_need(self):
        self.bad('[[stage]]\nname = "a"\nrun = "x"\nneeds = ["b"]\n', "needs unknown stage 'b'")

    def test_cycle(self):
        self.bad('[[stage]]\nname = "a"\nrun = "x"\nneeds = ["b"]\n[[stage]]\nname = "b"\nrun = "x"\nneeds = ["a"]\n', "cycle")

    def test_deploy_needs_environment(self):
        self.bad('[[stage]]\nname = "a"\nrun = "x"\non = ["deploy"]\n', "needs an environment")

    def test_bad_setup(self):
        self.bad('[[stage]]\nname = "a"\nrun = "x"\nsetup = ["java"]\n', "unknown setup")

    def test_reset(self):
        cfg = 'version = 1\n[[stage]]\nname = "a"\nrun = "x"\nmatrix = { m = ["p"] }\nreset = "rm -rf /tmp/{matrix.m}"\n'
        p = plan.plan(repo({"tests/ci.toml": cfg}), "ci", event="push")
        self.assertEqual(p["levels"][0]["include"][0]["reset"], ["rm -rf /tmp/p"])
        self.bad('[[stage]]\nname = "a"\nrun = "x"\nretry = 0\nreset = "y"\n', "reset runs only before a retry")
        self.bad('[[stage]]\nname = "a"\nrun = "x"\nreset = 3\n', "a.reset: expected a string or a list")

    def test_fetch_depth(self):
        cfg = ('version = 1\n[[stage]]\nname = "a"\nrun = "x"\n'
               '[[stage]]\nname = "b"\nrun = "x"\nfetch-depth = 0\nsetup = ["ghcr"]\n')
        p = plan.plan(repo({"tests/ci.toml": cfg}), "ci", event="push")
        stages = {s["name"]: s for level in p["levels"] for s in level["include"]}
        self.assertEqual(stages["a"]["fetch-depth"], 1)
        self.assertEqual(stages["b"]["fetch-depth"], 0)
        self.assertEqual(stages["b"]["setup"], ["ghcr"])

    def test_qemu_for_other_architectures(self):
        cfg = 'version = 1\n[[stage]]\nname = "images"\nrun = "x"\nsetup = ["qemu", "buildx"]\n'
        plan.plan(repo({"tests/ci.toml": cfg}), "ci", event="push")
        # The action sets QEMU up before buildx, or the builder can't target other platforms.
        action = (Path(__file__).resolve().parent.parent / "actions/stage/action.yml").read_text()
        self.assertLess(action.index("setup, 'qemu'"), action.index("setup, 'buildx'"))


class MatrixFrom(unittest.TestCase):
    def test_reads_projects_from_a_config_file(self):
        cfg = ('version = 1\n[[stage]]\nname = "e2e"\nrun = "pw --project={matrix.project}"\n'
               'matrix-from = { file = "pw.config.ts", after = "projects:", key = "project" }\n')
        pw = 'export default { name: "suite", projects: [ { name: "desktop" }, { name: "iphone" } ] }'
        p = plan.plan(repo({"tests/ci.toml": cfg, "pw.config.ts": pw}), "ci", event="push")
        self.assertEqual(labels(p)[0], ["e2e (desktop)", "e2e (iphone)"])
        self.assertEqual(p["levels"][0]["include"][1]["run"], ["pw --project=iphone"])


if __name__ == "__main__":
    unittest.main()
