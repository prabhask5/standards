"""install.sh: the command on a computer, from the repository, and again to update."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

TMP = tempfile.TemporaryDirectory(prefix="standards-tests-")
tempfile.tempdir = TMP.name  # what these tests make goes when they end

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ci"))
from standards_ci import config, own, release, setup, standard  # noqa: E402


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
        self.release("first", "2.0.0")
        self.lib, self.link = self.home / ".local/share/standards", self.home / ".local/bin/standards"

    def release(self, text: str, version: str) -> str:
        """A release of standards, with the files its CI makes for it (`[release]` of tests/ci.toml)."""
        (self.origin / "docs/NEWS.md").write_text(text)
        git(self.origin, "add", "-A")
        git(self.origin, "commit", "-qm", text)
        files = self.out / f"release/download/v{version}"
        files.mkdir(parents=True)
        cfg = config.load(ROOT).release
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.dict(os.environ, PYTHONPATH=""):
            release.build(self.origin, cfg, version, "amd64", files)
            release.collect(self.origin, cfg, f"v{version}", files)
        latest = self.out / "release/latest"
        shutil.rmtree(latest, ignore_errors=True)
        latest.mkdir()
        shutil.copytree(files, latest / "download")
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
        said = subprocess.run([str(self.link), "--version"], capture_output=True, text=True)
        self.assertEqual(said.stdout.strip(), f"standards 2.0.0 ({self.commit[:12]})")
        new = self.release("second", "2.1.0")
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
        new = self.release("second", "2.1.0")
        out = self.install()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.commit, new)

    def test_another_version_is_installed_by_its_name(self):
        first = git(self.origin, "rev-parse", "HEAD")
        self.release("second", "2.1.0")
        for name in ("v2.0.0", "2.0.0"):  # a release, back to it as well
            out = self.install(STANDARDS_VERSION=name)
            self.assertEqual((out.returncode, self.commit), (0, first), out.stderr)
            self.assertIn("Checked: it is what", out.stdout)
        out = self.install(STANDARDS_VERSION=first)
        self.assertEqual((out.returncode, self.commit), (0, first), out.stderr)
        self.assertNotIn("Checked", out.stdout)
        self.assertIn("nothing could not be downloaded", self.install(STANDARDS_VERSION="nothing").stderr)

    def test_what_is_not_what_was_built_is_not_installed(self):
        (self.out / "release/latest/download/SHA256SUMS").write_text("0" * 64 + "  standards.tar.gz\n")
        out = self.install()
        self.assertEqual(out.returncode, 1)
        self.assertIn("is not what standards' own CI built", out.stderr)
        self.assertFalse(self.lib.exists())
        shutil.rmtree(self.out / "release")  # and where there is no release yet, GitHub has the files
        self.assertEqual(self.install().returncode, 0)

    def update(self, *words: str, latest: str = "2.1.0", **env) -> subprocess.CompletedProcess:
        """`standards update`, of the command that is installed. GitHub leads from `latest` to the release's page."""
        page = self.out / f"release/tag/v{latest}"
        page.parent.mkdir(exist_ok=True)
        page.write_text("")
        env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "STANDARDS_RELEASE": f"file://{self.out}/release", "STANDARDS_SOURCE": f"file://{self.out}/source",
               "STANDARDS_PAUSE": "0", "STANDARDS_LATEST": f"file://{page}", "NO_COLOR": "1", **env}
        return subprocess.run([str(self.link), "update", *words], env=env, cwd=self.tmp, capture_output=True, text=True)

    def test_the_command_updates_itself(self):
        first = git(self.origin, "rev-parse", "HEAD")
        self.install()
        new = self.release("second", "2.1.0")
        out = self.update()
        self.assertEqual((out.returncode, self.commit), (0, new), out.stdout + out.stderr)
        self.assertIn("Updated: 2.0.0 is now 2.1.0", out.stdout)
        self.assertIn("What is new: https://github.com/prabhask5/standards/releases/tag/v2.1.0", out.stdout)
        self.assertNotIn("standards setup", out.stdout)
        out = self.update(STANDARDS_RELEASE="file:///nowhere")  # and downloads nothing that is there
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("standards 2.1.0 is the newest version", out.stdout)
        # Back to one that worked, by its number.
        out = self.update("2.0.0")
        self.assertEqual((out.returncode, self.commit), (0, first), out.stdout + out.stderr)
        self.assertIn("Updated: 2.1.0 is now 2.0.0", out.stdout)
        out = self.update("newest")
        self.assertEqual(out.returncode, 1)
        self.assertIn("is no version such as 2.1.0", out.stdout + out.stderr)
        # Without a network it says so, and what is there stays.
        out = self.update(STANDARDS_LATEST="http://127.0.0.1:1/")
        self.assertEqual((out.returncode, self.commit), (1, first))
        self.assertIn("Is this computer online?", out.stdout + out.stderr)

    def test_which_version_is_newer(self):
        for there, here, is_ in (("2.1.0", "2.0.0", True), ("2.10.0", "2.9.3", True), ("3.0.0", "2.9.9", True), ("2.0.0", "2.0.0", False), ("2.0.0", "2.1.0", False),
                                 ("2.0.0", "2026.12.30", True), ("2.1.0", "", True), ("", "2.0.0", False), ("v2", "2.0.0", False)):
            self.assertIs(setup._newer(there, here), is_, (there, here))

    def test_a_person_is_told_once_a_day_and_nobody_else(self):
        self.install()
        kept = self.home / ".cache/standards/newest.json"

        def runs(person=True, words=("suites",), **env):
            err = io.StringIO()
            err.isatty = lambda: person
            with mock.patch.object(standard, "KIT", self.lib), mock.patch.dict(os.environ, {"HOME": str(self.home), **env}), mock.patch.object(sys, "stderr", err), \
                    mock.patch.object(sys, "argv", ["standards", *words]), mock.patch.object(setup.subprocess, "Popen") as looks:
                for name in {"CI", "XDG_CACHE_HOME"} - env.keys():
                    os.environ.pop(name, None)
                setup.hint()
            return err.getvalue(), looks.called
        self.assertEqual(runs(person=False), ("", False))
        self.assertEqual(runs(CI="true"), ("", False))
        self.assertEqual(runs(words=("update",)), ("", False))
        self.assertEqual(runs(), ("", True), "it is looked up beside whoever works, and nothing waits for it")
        self.assertEqual(runs(), ("", False), "once a day")
        kept.write_text(json.dumps({**json.loads(kept.read_text()), "version": "2.1.0"}))
        self.assertEqual(runs(), ("\nstandards 2.1.0 is out, and this is 2.0.0: `standards update`\n", False))
        self.assertEqual(runs(), ("", False))
        kept.write_text(json.dumps({"asked": time.time() - 90_000, "told": time.time() - 90_000, "version": "2.1.0"}))
        self.assertEqual(runs(), ("\nstandards 2.1.0 is out, and this is 2.0.0: `standards update`\n", True))
        kept.write_text("not what it was")
        self.assertEqual(runs(), ("", False))
        # What looks it up writes it down.
        page = self.out / "release/tag/v2.2.0"
        page.parent.mkdir()
        page.write_text("")
        kept.write_text(json.dumps({"asked": 5}))
        subprocess.run([sys.executable, "-c", setup.LOOK, str(self.lib / "ci"), str(kept)], check=True, env={**os.environ, "STANDARDS_LATEST": f"file://{page}"})
        self.assertEqual(json.loads(kept.read_text()), {"asked": 5, "version": "2.2.0"})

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
