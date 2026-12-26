"""install.sh: the command on a computer, from the repository, and again to update."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

TMP = tempfile.TemporaryDirectory(prefix="standards-tests-")
tempfile.tempdir = TMP.name  # what these tests make goes when they end

ROOT = Path(__file__).resolve().parent.parent


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.com", *args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()


class Install(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home, self.origin = self.tmp / "a home", self.tmp / "origin"
        self.home.mkdir()
        for part in ("ci", "agents"):
            shutil.copytree(ROOT / part, self.origin / part, ignore=shutil.ignore_patterns("__pycache__"))
        git(self.origin, "init", "-q")
        self.release("first")
        self.lib, self.link = self.home / ".local/share/standards", self.home / ".local/bin/standards"

    def release(self, text: str) -> str:
        """A new commit of the repository, with the tag that repositories call moved to it."""
        (self.origin / "NEWS").write_text(text)
        git(self.origin, "add", "-A")
        git(self.origin, "commit", "-qm", text)
        git(self.origin, "tag", "-f", "v2")
        return git(self.origin, "rev-parse", "HEAD")

    def install(self, script: str | None = None, **env) -> subprocess.CompletedProcess:
        """As `curl … | sh` runs it."""
        env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "STANDARDS_REPOSITORY": str(self.origin), **env}
        return subprocess.run(["sh"], input=script or (ROOT / "install.sh").read_text(), env=env, cwd=self.tmp, capture_output=True, text=True)

    def test_the_command_works_and_a_second_run_updates_it(self):
        out = self.install()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("is not on your PATH yet", out.stdout)
        help_ = subprocess.run([str(self.link), "--help"], capture_output=True, text=True)
        self.assertEqual(help_.returncode, 0, help_.stderr)
        self.assertIn("check", help_.stdout)
        new = self.release("second")
        out = self.install(PATH=f"{self.link.parent}:{os.environ['PATH']}")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("run: standards check", out.stdout)
        self.assertEqual(git(self.lib, "rev-parse", "HEAD"), new)

    def test_a_clone_and_link_made_by_hand_is_updated(self):
        self.lib.parent.mkdir(parents=True)
        self.link.parent.mkdir(parents=True)
        git(self.tmp, "clone", "-q", "--branch", "v2", str(self.origin), str(self.lib))
        self.link.symlink_to(self.lib / "agents/bin/standards")
        new = self.release("second")
        out = self.install()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(git(self.lib, "rev-parse", "HEAD"), new)

    def test_another_version_is_installed_by_its_name(self):
        first = git(self.origin, "rev-parse", "HEAD")
        git(self.origin, "tag", "old")
        self.release("second")
        self.assertEqual(self.install(STANDARDS_VERSION="old").returncode, 0)
        self.assertEqual(git(self.lib, "rev-parse", "HEAD"), first)
        self.assertIn("could not download nothing", self.install(STANDARDS_VERSION="nothing").stderr)

    def test_a_command_that_is_somebody_elses_stays(self):
        self.link.parent.mkdir(parents=True)
        self.link.symlink_to("/opt/kit/agents/bin/standards")
        out = self.install()
        self.assertEqual(out.returncode, 1)
        self.assertIn("On a devbox it comes with the agent kit", out.stderr)
        self.assertEqual(os.readlink(self.link), "/opt/kit/agents/bin/standards")
        self.assertFalse(self.lib.exists())

    def test_changes_in_it_and_a_folder_of_that_name_stay(self):
        self.lib.mkdir(parents=True)
        (self.lib / "mine").write_text("x")
        self.assertIn("is not from this script", self.install().stderr)
        shutil.rmtree(self.lib)
        self.assertEqual(self.install().returncode, 0)
        (self.lib / "NEWS").write_text("mine")
        self.release("second")
        self.assertIn("has changes of yours", self.install().stderr)
        self.assertEqual((self.lib / "NEWS").read_text(), "mine")

    def test_an_old_python_is_said(self):
        tools = self.tmp / "tools"
        tools.mkdir()
        (tools / "python3").write_text("#!/bin/sh\ncase $2 in *platform*) echo 3.9.6 ;; *) exit 1 ;; esac\n")
        (tools / "python3").chmod(0o755)
        out = self.install(PATH=f"{tools}:{os.environ['PATH']}")
        self.assertEqual((out.returncode, out.stderr), (1, "install.sh: Python 3.11 or newer is needed; python3 here is 3.9.6.\n"))

    def test_a_download_cut_short_runs_nothing(self):
        text = (ROOT / "install.sh").read_text()
        self.install(script=text[: text.rindex("main")])
        self.assertEqual(list(self.home.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
