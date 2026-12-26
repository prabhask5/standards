"""A version is tried on the repositories that call it before their tag moves (ci/neighbours.py)."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ci"))
import neighbours  # noqa: E402

TMP = tempfile.TemporaryDirectory(prefix="standards-tests-")
tempfile.tempdir = TMP.name  # what these tests make goes when they end


class Neighbours(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.repo = self.tmp / "theirs"
        self.repo.mkdir()
        (self.repo / "README.md").write_text("# theirs\n")
        for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "all"]):
            subprocess.run(["git", *args], cwd=self.repo, check=True)

    def version(self, name: str, fails: str = "") -> Path:
        """A pipeline that passes everything but one thing."""
        at = self.tmp / name
        (at / "ci").mkdir(parents=True)
        (at / "ci/standards.py").write_text(f"import sys\nprint('looked at', *sys.argv[1:])\nsys.exit({fails!r} in sys.argv if {fails!r} else 0)\n")
        return at

    def broken(self, old: Path, new: Path) -> list[str]:
        return neighbours.compare(old, new, "example/theirs", str(self.repo))

    def test_what_passed_and_fails_now_is_this_versions_fault(self):
        found = self.broken(self.version("old"), self.version("new", "hygiene"))
        self.assertEqual(len(found), 1)
        self.assertIn("example/theirs: hygiene passes with the version it calls now and fails with this one", found[0])
        self.assertIn("looked at run hygiene", found[0])

    def test_what_failed_before_is_the_repositorys(self):
        self.assertEqual(self.broken(self.version("old", "sync"), self.version("new", "sync")), [])

    def test_without_an_older_version_everything_must_pass(self):
        self.assertEqual(len(self.broken(self.tmp / "none", self.version("new", "plan"))), 1)

    def test_the_pipeline_of_this_commit_passes_on_a_plain_repository(self):
        self.assertEqual(self.broken(self.tmp / "none", Path(__file__).resolve().parents[1]), [])


if __name__ == "__main__":
    unittest.main()
