"""scripts/adopt.sh: a copy of the repository is pointed at someone else's account."""

import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class Adopt(unittest.TestCase):
    maxDiff = 0
    longMessage = False
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()) / "copy"
        shutil.copytree(ROOT, self.dir, ignore=shutil.ignore_patterns(".git", "__pycache__"))

    def adopt(self, *args):
        return subprocess.run([str(self.dir / "scripts/adopt.sh"), *args], capture_output=True, text=True)

    def test_points_everything_at_the_new_repository(self):
        out = self.adopt("octocat/ci", "Mona Octocat")
        self.assertEqual(out.returncode, 0, out.stderr)
        for f in [".github/workflows/pipeline.yml", "templates/ci.yml", "templates/pre-push", "standard.toml"]:
            text = (self.dir / f).read_text()
            self.assertNotIn("prabhask5", text, msg=f"{f} still names prabhask5")
        self.assertIn("uses: octocat/ci/.github/workflows/pipeline.yml@main", (self.dir / "templates/ci.yml").read_text())
        self.assertIn("uses: octocat/ci/actions/stage@main", (self.dir / ".github/workflows/pipeline.yml").read_text())
        std = tomllib.loads((self.dir / "standard.toml").read_text())
        self.assertEqual(std["owner"], "octocat")
        self.assertEqual(std["audit"]["license_holder"], "Mona Octocat")
        # The original owner's repositories (their descriptions and exceptions) don't come along;
        # this repository's own entry does, under the copy's name.
        self.assertEqual(sorted(std["repos"]), [".github", "ci"])
        self.assertEqual(std["repos"]["ci"]["skip"], ["files"])
        self.assertNotIn("prabhask5", (self.dir / ".githooks/pre-push").read_text())

    def test_keeps_the_license(self):
        self.adopt("octocat/ci", "Mona Octocat")
        self.assertIn("Copyright (c) 2026 Claude Code", (self.dir / "LICENSE").read_text())

    def test_refuses_bad_arguments(self):
        self.assertEqual(self.adopt("not a repo", "x").returncode, 2)
        self.assertEqual(self.adopt("octocat/ci").returncode, 2)


if __name__ == "__main__":
    unittest.main()
