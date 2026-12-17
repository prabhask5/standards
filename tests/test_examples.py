"""Every file in examples/ is a valid tests/ci.toml: it plans for each mode with its sync check clean."""

import re
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ci"))
import plan  # noqa: E402

MANIFESTS = {"Cargo.toml": "[package]\nname = 'mytool'\nversion = '1.0.0'\n",
             "package.json": '{"name": "app", "version": "1.0.0", "packageManager": "pnpm@10.0.0"}',
             "go.mod": "module example.com/service\n\ngo 1.25\n", "pyproject.toml": "[project]\nname = 'lib'\n",
             "tests/playwright.config.ts": 'export default { projects: [{ name: "chromium" }, { name: "webkit" }] }'}


def example_file(glob: str) -> str:
    """A path the glob matches: {a,b} -> a, **/ -> nothing, * -> x."""
    glob = re.sub(r"\{([^,}]+)[^}]*\}", r"\1", glob)
    return glob.replace("**/", "").replace("**", "x").replace("*", "x")


def repo_for(example: Path) -> Path:
    cfg = tomllib.loads(example.read_text())
    d = Path(tempfile.mkdtemp())
    files = dict(MANIFESTS)
    files["tests/ci.toml"] = example.read_text()
    for stage in cfg.get("stage", []):
        for glob in stage.get("covers", []):
            files[example_file(glob)] = ""
        services = stage.get("services", [])
        for compose in [services] if isinstance(services, str) else services:
            files[compose] = "services: {}\n"
    for path, text in files.items():
        (d / path).parent.mkdir(parents=True, exist_ok=True)
        (d / path).write_text(text)
    subprocess.run(["git", "init", "-q"], cwd=d, check=True)
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    return d


class Examples(unittest.TestCase):
    def test_every_example_plans_cleanly(self):
        examples = sorted((ROOT / "examples").glob("*.toml"))
        self.assertGreaterEqual(len(examples), 4)
        for ex in examples:
            with self.subTest(example=ex.name):
                d = repo_for(ex)
                for event in ("pull_request", "push"):
                    p = plan.plan(d, "ci", event=event)
                    self.assertEqual(p["sync"], [], p["sync"])
                    self.assertTrue(p["stages"])
                plan.plan(d, "nightly")
                if tomllib.loads(ex.read_text()).get("release"):
                    p = plan.plan(d, "release", ref="refs/tags/v1.0.0")
                    self.assertEqual(p["release"]["tag"], "v1.0.0")


if __name__ == "__main__":
    unittest.main()
