"""install.sh: the command on a computer, from the repository, and again to update."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TMP = tempfile.TemporaryDirectory(prefix="standards-tests-")
tempfile.tempdir = TMP.name  # what these tests make goes when they end

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ci"))
from standards_ci import own  # noqa: E402


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.com", "-c", "commit.gpgsign=false", *args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()


class Install(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home, self.origin, self.out = self.tmp / "a home", self.tmp / "origin", self.tmp / "there"
        self.home.mkdir()
        for part in (*own.FOLDERS, "dashboard/compose.yml", *own.FILES, "install.sh"):
            to = self.origin / part
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(ROOT / part, to, ignore=shutil.ignore_patterns("__pycache__")) if (ROOT / part).is_dir() else shutil.copy(ROOT / part, to)
        git(self.origin, "init", "-q")
        self.release("first")
        self.lib, self.link = self.home / ".local/share/standards", self.home / ".local/bin/standards"

    def release(self, text: str) -> str:
        """A version of standards, as its CI gives it out (ci/update.py --pack)."""
        (self.origin / "docs/NEWS.md").write_text(text)
        git(self.origin, "add", "-A")
        git(self.origin, "commit", "-qm", text)
        subprocess.run([sys.executable, str(ROOT / "ci/update.py"), "--pack", str(self.out / "release")], cwd=self.origin, check=True)
        sha = git(self.origin, "rev-parse", "HEAD")
        (self.out / "source").mkdir(exist_ok=True)
        subprocess.run(["git", "archive", "--format=tar.gz", f"--prefix=standards-{sha}/", "-o", str(self.out / "source" / sha), "HEAD"], cwd=self.origin, check=True)
        shutil.copy(self.out / "source" / sha, self.out / "source/v2")
        return sha

    def install(self, script: str | None = None, **env) -> subprocess.CompletedProcess:
        """As `curl … | sh` runs it."""
        env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "STANDARDS_RELEASE": f"file://{self.out}/release", "STANDARDS_SOURCE": f"file://{self.out}/source", "STANDARDS_PAUSE": "0", **env}
        return subprocess.run(["sh"], input=script or (ROOT / "install.sh").read_text(), env=env, cwd=self.tmp, capture_output=True, text=True)

    @property
    def commit(self) -> str:
        return json.loads((self.lib / "release.json").read_text())["commit"]

    def test_the_command_works_and_a_second_run_updates_it(self):
        out = self.install()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("is not on your PATH yet", out.stdout)
        self.assertIn("Checked: it is what standards' own CI built", out.stdout)
        help_ = subprocess.run([str(self.link), "--help"], capture_output=True, text=True)
        self.assertEqual(help_.returncode, 0, help_.stderr)
        self.assertIn("check", help_.stdout)
        new = self.release("second")
        (self.lib / "docs/old.md").write_text("of the version before")
        out = self.install(PATH=f"{self.link.parent}:{os.environ['PATH']}")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("Next: `standards setup`", out.stdout)
        self.assertEqual(self.commit, new)
        self.assertFalse((self.lib / "docs/old.md").exists())
        self.assertEqual(sorted(p.name for p in self.lib.parent.iterdir()), ["standards"])
        # Set up with it, an account gets a whole framework: everything a copy has is in there.
        made = subprocess.run([sys.executable, str(self.lib / "ci/standards_ci/own.py"), "--into", str(self.tmp), "--name", "alex/my-standards", "--commit", new, "--version", "x"], capture_output=True, text=True)
        self.assertEqual(made.returncode, 0, made.stderr)

    def test_a_clone_from_before_is_replaced(self):
        self.lib.parent.mkdir(parents=True)
        self.link.parent.mkdir(parents=True)
        git(self.tmp, "clone", "-q", str(self.origin), str(self.lib))
        self.link.symlink_to(self.lib / "agents/bin/standards")
        (self.lib / "docs/NEWS.md").write_text("mine")
        self.assertIn("has changes of yours", self.install().stderr)
        git(self.lib, "checkout", "-q", ".")
        new = self.release("second")
        out = self.install()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.commit, new)

    def test_another_version_is_installed_by_its_name(self):
        first = git(self.origin, "rev-parse", "HEAD")
        self.release("second")
        out = self.install(STANDARDS_VERSION=first)
        self.assertEqual((out.returncode, self.commit), (0, first), out.stderr)
        self.assertNotIn("Checked", out.stdout)
        self.assertIn("nothing could not be downloaded", self.install(STANDARDS_VERSION="nothing").stderr)

    def test_what_is_not_what_was_built_is_not_installed(self):
        (self.out / "release/SHA256SUMS").write_text("0" * 64 + "  standards.tar.gz\n")
        out = self.install()
        self.assertEqual(out.returncode, 1)
        self.assertIn("is not what standards' own CI built", out.stderr)
        self.assertFalse(self.lib.exists())
        shutil.rmtree(self.out / "release")  # and where there is no release yet, GitHub has the files
        self.assertEqual(self.install().returncode, 0)

    def test_a_command_that_is_somebody_elses_stays(self):
        self.link.parent.mkdir(parents=True)
        self.link.symlink_to("/opt/kit/agents/bin/standards")
        out = self.install()
        self.assertEqual(out.returncode, 1)
        self.assertIn("On a devbox it comes with the agent kit", out.stderr)
        self.assertEqual(os.readlink(self.link), "/opt/kit/agents/bin/standards")
        self.assertFalse(self.lib.exists())

    def test_a_folder_of_that_name_stays(self):
        self.lib.mkdir(parents=True)
        (self.lib / "mine").write_text("x")
        self.assertIn("is not from this script", self.install().stderr)
        self.assertTrue((self.lib / "mine").exists())

    def test_an_old_python_is_said_with_what_to_do(self):
        tools = self.tmp / "tools"
        tools.mkdir()
        for name in ("sh", "uname", "mktemp", "rm", "cat"):
            (tools / name).symlink_to(shutil.which(name))
        (tools / "python3").write_text("#!/bin/sh\ncase $2 in *platform*) echo 3.9.6 ;; *) exit 1 ;; esac\n")
        (tools / "python3").chmod(0o755)
        for system, step in (("Darwin", "press the yellow button"), ("Linux", "python3")):
            (tools / "uname").unlink()
            (tools / "uname").write_text(f"#!/bin/sh\necho {system}\n")
            (tools / "uname").chmod(0o755)
            text = (ROOT / "install.sh").read_text().replace("/opt/homebrew/bin/python3 /usr/local/bin/python3", "")
            out = self.install(script=text, PATH=str(tools))
            self.assertEqual(out.returncode, 1)
            self.assertIn("This computer has 3.9.6.", out.stdout)
            self.assertIn(step, out.stdout)
            self.assertIn("run the same line again", out.stdout)

    def test_a_download_cut_short_runs_nothing(self):
        text = (ROOT / "install.sh").read_text()
        self.install(script=text[: text.rindex("main")])
        self.assertEqual(list(self.home.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
