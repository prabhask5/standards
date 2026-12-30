"""`standards setup`, from the first question to the last, in an account made up for it (fakes/github/account.py). The
command runs as it is; only GitHub, the browser and the person are played."""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ci"))
sys.path.insert(0, str(ROOT / "tests/fakes/github"))
sys.path.insert(0, str(ROOT / "reconcile"))
import account  # noqa: E402
import reconcile  # noqa: E402
from sealed import opens  # noqa: E402
from standards_ci import app, github, own, seal, setup, standard, talk, toml  # noqa: E402

PEM = subprocess.run(["openssl", "genrsa", "2048"], capture_output=True, text=True).stdout


class Curve(unittest.TestCase):
    def test_the_published_vectors(self):
        # RFC 7748 § 5.2.
        k = bytes.fromhex("a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4")
        u = bytes.fromhex("e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c")
        self.assertEqual(seal.x25519(k, u).hex(), "c3da55379de9c6908e94ea4df28d084f32eccf03491c71f754b4075577a28552")
        # And what libsodium 1.0.18 made of these (PyNaCl 1.5, crypto_box).
        shared = seal.x25519(bytes(range(33, 65)), seal.x25519(bytes(range(1, 33)), (9).to_bytes(32, "little")))
        self.assertEqual(seal.box(shared, bytes(range(24)), b"What only its owner may read. " * 5).hex(), "210a6f510bf481ebae61028d055691e2459dba2d7a5213be80d228778c627eca1b6f66260ed2d6159cff2afc8c745a2b4838175c4a033d7197e10dfc28275fde3b5f043a47983ef5f90c6a53f00a863ae9f4d1113ae8a9eb389d5ecb9436f1de7e5a1ab0e19fed0fd85fc64699025ecfc02f9d6de719f3b1c5a7d0b07adf401688aedcc8ce70b7117f8b74c7520ba4134fe1b505c8b42312f38da44e60ad35fbdf6b9166bb18")


class World(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.at = Path(d.name)
        self.gh = account.Account(key=PEM)
        self.gh.box = opens()
        self.addCleanup(self.gh.close)
        for r in (account.Repo("atlas", files={"count.py": "", "tests/test_count.py": "import unittest\n", "LICENSE": "MIT License\n"}),
                  account.Repo("harbor", files={"README.md": "# Harbor", ".github/workflows/build.yml": "on: push\n", "LICENSE": "MIT License\n"}),
                  account.Repo("vault", private=True, files={"README.md": "# Vault"})):
            self.gh.repos[r.name] = r
        (self.at / "home").mkdir()
        for where, what, to in ((github, "API", self.gh.url), (github, "WEB", self.gh.url), (app, "API", self.gh.url), (reconcile, "API", self.gh.url), (standard, "RAW", self.gh.url), (setup, "PATIENCE", 20), (setup, "STEP", 0.05)):
            self.patch(mock.patch.object(where, what, to))
        self.patch(mock.patch.object(setup.webbrowser, "open", self.gh.browser))
        self.patch(mock.patch.object(github, "TRIES", 1))
        self.patch(mock.patch.dict(os.environ, {"STANDARDS_CONFIG": str(self.at / "config"), "HOME": str(self.at / "home"), "NO_COLOR": "1"}))
        self.patch(mock.patch.object(reconcile, "STANDARDS_REPO", "nobody/none"))
        for gone in ("STANDARDS_APP_ID", "STANDARDS_APP_KEY", "GH_TOKEN", "GITHUB_TOKEN", "GITHUB_ACTIONS", "GITHUB_REPOSITORY"):
            os.environ.pop(gone, None)
        app._kept.clear()

    def patch(self, p):
        p.start()
        self.addCleanup(p.stop)

    def run_(self, work, *answers: str) -> str:
        said = self.at / "answers"
        said.write_text("\n".join(answers) + "\n")
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"STANDARDS_ANSWERS": str(said)}), contextlib.redirect_stdout(out):
            self.code = work()
        self.left = said.read_text().strip()
        return out.getvalue()

    def setup(self, *answers: str, what: str = "") -> str:
        return self.run_(lambda: setup.main(what), *answers)

    @property
    def mine(self) -> account.Repo:
        return self.gh.repos["my-standards"]


class Core(World):
    def test_three_questions_and_everything_calls_it(self):
        said = self.setup("y", "", "1")
        self.assertEqual((self.code, self.left), (0, ""), said)
        files = self.mine.files()
        # Its own copy, which calls itself, and settings that hold nothing but whose they are.
        self.assertIn("uses: alex/my-standards/.github/workflows/standards.yml@v2", files["templates/ci.yml"])
        self.assertTrue(files["README.md"].startswith("# alex/my-standards\n"))
        self.assertEqual([at for at in re.findall(r"\]\((?!https)([^)]+)\)", files["README.md"]) if at not in files], [])
        self.assertNotIn("repository: prabhask5/standards", files[".github/workflows/standards.yml"])
        self.assertEqual(tomllib.loads(files["standard.toml"]), {"owner": "alex", "repositories": "all"})
        self.assertEqual(json.loads(files["framework.json"])["from"], "prabhask5/standards")
        self.assertIn(self.mine.refs["tags/v2"], self.mine.commits)
        self.assertEqual(self.mine.secrets["actions"], {"STANDARDS_APP_ID": "77", "STANDARDS_APP_KEY": PEM})
        # One with no CI has the file at once, one with other CI by a pull request; both from the owner's copy.
        self.assertIn("alex/my-standards", self.gh.repos["atlas"].files()[".github/workflows/ci.yml"])
        self.assertNotIn(".github/workflows/ci.yml", self.gh.repos["harbor"].files())
        self.assertEqual([p["state"] for p in self.gh.repos["harbor"].pulls], ["open"])
        self.assertIn("alex/my-standards", self.gh.repos["harbor"].files(self.gh.repos["harbor"].pulls[0]["head"]["sha"])[".github/workflows/ci.yml"])
        self.assertIn("✓ 1 pull request is open. It merges by itself.", said)
        self.assertIn("1 of 3 · Your GitHub App", said)
        self.assertIn("standards is set up. There is more", said)
        self.assertEqual((self.at / "config/app.pem").stat().st_mode & 0o777, 0o600)
        self.assertNotIn("PRIVATE KEY", said)
        self.assertNotIn("ghu_", (self.at / "config/setup.json").read_text())

    def test_a_no_changes_nothing(self):
        said = self.setup("n")
        self.assertEqual(self.code, 1)
        self.assertIn("Nothing was changed.", said)
        self.assertEqual((self.gh.app, set(self.gh.repos)), (None, {"atlas", "harbor", "vault"}))
        self.assertFalse((self.at / "config").exists())

    def test_cut_off_anywhere_it_goes_on_and_makes_nothing_twice(self):
        for where, answers in ((r"POST .*/git/trees", ("y", "")), (r"PUT .*secrets/STANDARDS_APP_KEY", ()), (r"PATCH .*git/refs/heads/main|POST .*/pulls$", ("1",))):
            self.gh.breaks = where
            said = self.setup(*answers)
            self.assertIn("Run `standards setup` again", said + "Run `standards setup` again" * (self.code == 0), where)
        said = self.setup()
        self.assertEqual(self.code, 0, said)
        self.assertIn("Your App is there", said)
        self.assertEqual(sum("POST /user/repos" in x for x in self.gh.asked), 1)
        self.assertEqual(sum("conversions" in x for x in self.gh.asked), 1)
        self.assertEqual(set(self.mine.secrets["actions"]), {"STANDARDS_APP_ID", "STANDARDS_APP_KEY"})

    def test_a_name_that_is_taken_and_only_some_repositories(self):
        self.gh.repos["my-standards"] = account.Repo("my-standards", files={"notes.md": "something else"})
        self.gh.repos["hidden"] = account.Repo("hidden", private=True, files={"framework.json": "{}"})
        said = self.setup("y", "my-standards", "bad name", "hidden", "ci", "3", "1 3")
        self.assertEqual(self.code, 0, said)
        for why in ("is taken, by a repository of yours", "has other things in it", "Letters, digits", "GitHub lets a public repository use only public ones. Another"):
            self.assertIn(why, " ".join(said.split()))
        files = self.gh.repos["ci"].files()
        self.assertEqual(tomllib.loads(files["standard.toml"])["repositories"], ["atlas", f"id:{self.gh.number('hidden')}"], "a private one is not named where everybody reads")
        self.assertIn("alex/ci/", self.gh.repos["atlas"].files()[".github/workflows/ci.yml"])
        self.assertEqual(self.gh.repos["vault"].files(), {"README.md": "# Vault"})


class Moves(World):
    """An account from before there were copies: its repositories call a standards repository with settings in it."""

    def setUp(self):
        super().setUp()
        old = (ROOT / "templates/ci.yml").read_text().replace("prabhask5/standards", "alex/standards")
        self.gh.repos["standards"] = account.Repo("standards", files={"standard.toml": '# old\nowner = "alex"\n\n[repos.vault]\nskip = ["nightly"]\n', "templates/ci.yml": old})
        for name in ("atlas", "harbor"):
            r = self.gh.repos[name]
            r.commit({**r.files(), ".github/workflows/ci.yml": old}, [r.refs["heads/main"]], "calls it", "heads/main")

    def reconcile(self, *names):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(out):
            for at, (_, text) in {**own.copied("alex/my-standards"), own.ABOUT: ("", "{}"), "standard.toml": ("", self.mine.files()["standard.toml"])}.items():
                (Path(d) / at).parent.mkdir(parents=True, exist_ok=True)
                (Path(d) / at).write_text(text)
            with mock.patch.object(reconcile, "ROOT", Path(d)), mock.patch.object(reconcile, "STANDARDS_REPO", "alex/my-standards"):
                setup.signed_in()
                reconcile.main(["--apply", "--standard", f"{d}/standard.toml", *(x for n in names for x in ("--repo", n))])
        return out.getvalue()

    def test_one_comes_over_first_and_the_others_once_it_is_green(self):
        said = self.setup("y", "", "1", "nothing", "harbor")
        self.assertEqual(self.code, 0, said)
        self.assertIn("Your settings come from alex/standards", said)
        mine = tomllib.loads(self.mine.files()["standard.toml"])
        self.assertEqual((mine["owner"], mine["repos"]["vault"], mine["move"]), ("alex", {"skip": ["nightly"]}, {"first": "harbor"}))
        self.assertIn("One of these: atlas, harbor.", said)
        atlas, harbor = self.gh.repos["atlas"], self.gh.repos["harbor"]
        self.assertEqual((len(harbor.pulls), len(atlas.pulls)), (1, 0))
        self.assertIn("comes over once harbor is green here", self.reconcile("atlas"))
        harbor.refs["heads/main"] = harbor.pulls[0]["head"]["sha"]
        self.assertIn("comes over once harbor is green here", self.reconcile("atlas"))
        harbor.runs = [{"status": "completed", "conclusion": "success", "created_at": "2026-12-29T09:00:00Z"}]
        self.assertIn("files: open pull request", self.reconcile("atlas"))
        self.assertEqual(len(atlas.pulls), 1)

    def test_nothing_is_done_before_the_owner_said_with_which(self):
        # The push that makes the copy starts its reconciler, while the third question is still on the screen.
        self.setup("y", "")
        self.gh.repos["my-standards"].commit({**self.mine.files(), "standard.toml": 'owner = "alex"\n'}, [self.mine.refs["heads/main"]], "x", "heads/main")
        self.assertIn("Nobody has said yet", self.reconcile("harbor"))
        self.assertEqual(self.gh.repos["harbor"].pulls, [])

    def test_one_that_is_left_out_loses_what_it_had_from_before(self):
        old = self.gh.repos["harbor"].files()[".github/workflows/ci.yml"]
        vault = self.gh.repos["vault"]
        vault.commit({**vault.files(), ".github/workflows/ci.yml": old}, [vault.refs["heads/main"]], "calls it", "heads/main")
        vault.runs = [{"id": 1, "status": "queued", "event": "workflow_dispatch", "display_title": "CI"}, {"id": 2, "status": "in_progress", "event": "push", "display_title": "x"}]
        said = self.setup("y", "", "2", "4", "harbor")
        self.assertEqual((self.code, self.left), (0, ""), said)
        self.assertIn("vault  (private)", said)
        self.assertEqual(vault.files(), {"README.md": "# Vault"}, said)
        self.assertEqual([r["status"] for r in vault.runs], ["completed", "in_progress"], "what waits is cancelled, what runs comes to its end")
        mine = tomllib.loads(self.mine.files()["standard.toml"])
        self.assertEqual((mine["repositories"], mine["leave_out"]), ("all", [f"id:{self.gh.number('vault')}"]))
        # And one the owner leaves out later, in the dashboard, which only writes it down.
        setup.write("alex/my-standards", lambda t: toml.put(t, (), "leave_out", ["atlas"]), "x")
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "FAKE"}):
            said = self.reconcile()
        self.assertIn("alex/atlas is left out", said)
        self.assertNotIn(".github/workflows/ci.yml", self.gh.repos["atlas"].files())

    def test_the_one_from_before_leaves_what_came_over_alone(self):
        r = self.gh.repos["atlas"]
        r.commit({**r.files(), ".github/workflows/ci.yml": (ROOT / "templates/ci.yml").read_text().replace("prabhask5/standards", "alex/my-standards")}, [], "came over", "heads/main")
        self.setup("n")
        self.gh.installed = True
        os.environ["GITHUB_TOKEN"] = "FAKE"
        out = io.StringIO()
        (self.at / "standard.toml").write_text('owner = "alex"\n')
        (self.at / "defaults.toml").write_text((ROOT / "defaults.toml").read_text())
        with mock.patch.object(reconcile, "STANDARDS_REPO", "alex/standards"), contextlib.redirect_stdout(out):
            reconcile.main(["--standard", str(self.at / "standard.toml"), "--repo", "atlas"])
        self.assertIn("left to alex/my-standards", out.getvalue())
        self.assertIn("0 change(s)", out.getvalue())


class After(World):
    def setUp(self):
        super().setUp()
        self.setup("y", "", "1")
        self.assertEqual(self.code, 0)

    def test_one_out_and_in_again(self):
        self.gh.repos["atlas"].rulesets.append({"id": 9, "name": "standard: default branch"})
        said = self.run_(lambda: setup.take_out("atlas"), "n")
        self.assertIn("Nothing was changed.", said)
        said = self.run_(lambda: setup.take_out("Atlas"), "y")
        self.assertIn("atlas is out", said)
        atlas = self.gh.repos["atlas"]
        self.assertNotIn(".github/workflows/ci.yml", atlas.files())
        self.assertIn("count.py", atlas.files())
        self.assertEqual(atlas.rulesets, [])
        mine = lambda: tomllib.loads(self.mine.files()["standard.toml"])  # noqa: E731
        self.assertEqual((mine()["repositories"], mine()["leave_out"]), ("all", ["atlas"]), "a new one is still held to it")
        said = self.setup(what="atlas")
        self.assertIn("alex/my-standards", atlas.files()[".github/workflows/ci.yml"], said)
        self.assertNotIn("leave_out", mine())

    def test_all_of_it_goes_away(self):
        said = self.run_(setup.remove, "yes")
        self.assertIn("Nothing was changed.", said)
        self.assertIn("my-standards", self.gh.repos)
        said = self.run_(setup.remove, "alex/my-standards")
        self.assertEqual(self.gh.gone, {"my-standards"}, said)
        self.assertFalse(self.gh.installed)
        self.assertNotIn(".github/workflows/ci.yml", self.gh.repos["atlas"].files())
        self.assertEqual(sorted(p.name for p in (self.at / "config").iterdir()), [])
        self.assertIn("Delete GitHub App", said)

    def test_alone_it_says_how_everything_stands(self):
        said = self.run_(setup.overview)
        self.assertIn("· Repositories    3. In harbor the pull request that brings it is still open", " ".join(said.split("\n")))
        self.assertIn("· The dashboard   none yet", said)
        self.assertIn("`standards setup iphone`", said)

    def test_the_dashboard(self):
        (self.at / "there").mkdir()
        here = os.getcwd()
        os.chdir(self.at / "there")
        self.addCleanup(os.chdir, here)
        answers = iter([(None, "the name leads nowhere yet"), (None, "the name leads nowhere yet"), ({"name": "standards", "version": "2026.12.29", "configured": False}, "")])
        self.gh.deliveries = [{"status_code": 202, "duration": 0.21, "url": "https://ci.example.com/hooks/github"}]
        with mock.patch.object(setup, "answers", lambda at: next(answers)):
            said = self.setup("not a name", "ci.example.com", "", what="dashboard")
        self.assertEqual(self.code, 0, said)
        env = (self.at / "there/standards-dashboard/.env").read_text()
        self.assertIn("ADDRESS=https://ci.example.com\n", env)
        self.assertEqual((self.at / "there/standards-dashboard/.env").stat().st_mode & 0o777, 0o600)
        key = next(line for line in env.splitlines() if line.startswith("GITHUB_APP_KEY=")).split("=", 1)[1].strip("'").replace("\\n", "\n")
        self.assertEqual(key, PEM.strip())
        first = next(line for line in env.splitlines() if line.startswith("SETUP_KEY=")).split("=")[1]
        self.assertIn(f"https://ci.example.com/first/{first}", said)
        self.assertNotIn("PRIVATE KEY", said)
        self.assertIn("GitHub's events reach it, after 0.2 s", said)
        self.assertEqual(tomllib.loads(self.mine.files()["standard.toml"])["dashboard"]["address"], "https://ci.example.com")
        self.assertEqual(self.mine.secrets["actions"]["STANDARDS_DASHBOARD"], "https://ci.example.com")
        for name in ("ADDRESS", "SETUP_KEY", "GITHUB_APP_ID", "GITHUB_APP_KEY"):
            self.assertIn(f"${{{name}:-", (self.at / "there/standards-dashboard/compose.yml").read_text())


    def test_settings_with_questions_and_each_taken_back(self):
        mine = lambda: tomllib.loads(self.mine.files()["standard.toml"])  # noqa: E731
        said = self.run_(setup.choices, "1", "y", "4", "3", "y", "3", "sam", "6")
        self.assertEqual((self.code, self.left), (0, ""), said)
        self.assertEqual((mine()["updates"], mine()["repos"], mine()["people"]), ({"when": "when I say so"}, {"vault": {"skip": ["nightly"]}}, {"may_write": ["sam"]}))
        self.assertIn("It is private, so a night takes some of your free minutes.", " ".join(said.split()))
        numbers = [int(x) for x in re.findall(r"standards undo (\d+)", said.replace("\n", " "))]
        self.assertEqual(len(numbers), 3, said)
        # The one in the middle goes back, and the one after it stays.
        said = self.run_(lambda: setup.guarded(lambda: setup.undo(numbers[1]), "x"))
        self.assertEqual((self.code, mine().get("repos"), mine()["people"]), (0, None, {"may_write": ["sam"]}), said)
        said = self.run_(lambda: setup.guarded(lambda: setup.undo(99), "x"))
        self.assertIn("There is no change 99", said)
        # Fewer repositories: the one that goes loses its file, by a pull request of its own.
        said = self.run_(setup.choices, "2", "2 3", "6")
        self.assertEqual((mine()["repositories"], mine()["leave_out"]), ("all", ["atlas"]), said)
        self.assertNotIn(".github/workflows/ci.yml", self.gh.repos["atlas"].files())

    def test_apps_have_the_dashboards_domain_the_other_way_round(self):
        said = self.setup(what="iphone")
        self.assertIn("There is no dashboard yet", said)
        setup.signed_in()
        setup.write("alex/my-standards", lambda t: toml.put(t, ("dashboard",), "address", "https://ci.example.com"), "x")
        from standards_ci import phones
        with mock.patch.object(phones, "setup", lambda again: 0):
            said = self.setup("com", "", what="iphone")
        self.assertEqual(tomllib.loads(self.mine.files()["standard.toml"])["iphone"], {"prefix": "com.example", "domain": "example.com"}, said)


class Copy(unittest.TestCase):
    def test_a_copy_calls_itself_and_nobody_else(self):
        files = own.copied("alex/my-standards")
        for at, (_, text) in files.items():
            for line in text.splitlines():
                if "prabhask5/standards" in line and (at.startswith(".github/") or at.startswith("templates/")):
                    self.assertIn("https://", line, at)
        self.assertIn("ref: ", files[".github/workflows/standards.yml"][1])
        self.assertNotIn("standard.toml", files)
        self.assertEqual(files["agents/bin/standards"][0], "100755")
        for named in (".github/workflows/reconcile.yml", ".github/workflows/canary.yml", ".github/workflows/update.yml"):  # what they run is in the copy
            for script in re.findall(r"python3 ((?:ci|reconcile)/[\w/.-]+\.py)", files[named][1]):
                self.assertIn(script, files, named)

    def test_a_new_version_leaves_what_is_the_owners(self):
        with tempfile.TemporaryDirectory() as d:
            into = Path(d)
            (into / "standard.toml").write_text('owner = "alex"\n')
            (into / "old.py").write_text("")
            (into / own.ABOUT).write_text(own.about("prabhask5/standards", "1" * 40, "2026.12.01", ["old.py"]))
            own.write(into, "alex/my-standards", "prabhask5/standards", "2" * 40, "2026.12.29")
            self.assertFalse((into / "old.py").exists())
            self.assertEqual((into / "standard.toml").read_text(), 'owner = "alex"\n')
            self.assertEqual(standard.read(into / "standard.toml")["ruleset"]["required_check"], "ci / required")
            self.assertTrue(os.access(into / "agents/bin/standards", os.X_OK))


class Toml(unittest.TestCase):
    TEXT = '# mine\nowner = "alex"\n\n[people]\n# who else\nmay_write = [\n  "sam", # a friend\n]\n\n# about vault\n[repos.vault]\nskip = ["nightly"] # private\n'

    def test_one_line_changes_and_the_others_stay(self):
        new = toml.put(self.TEXT, ("repos", "vault"), "skip", ["audit"])
        self.assertEqual(new, self.TEXT.replace('["nightly"]', '["audit"]'))
        new = toml.put(self.TEXT, ("people",), "may_write", [])
        self.assertIn("# who else\nmay_write = []\n\n# about vault", new)
        new = toml.put(self.TEXT, ("people",), "asks", True)
        self.assertIn("]\nasks = true\n\n# about vault", new)
        new = toml.put(self.TEXT, ("repos", "vault"), "skip", None)
        self.assertNotIn("skip", new)
        self.assertIn('[repos."a.b"]\nskip = ["x"]\n', toml.put(self.TEXT, ("repos", "a.b"), "skip", ["x"]))


class Talk(unittest.TestCase):
    def test_the_answers_stand_under_each_other_at_any_width(self):
        for wide in (40, 78, 200):
            out = io.StringIO()
            with mock.patch.object(talk.shutil, "get_terminal_size", lambda *_: os.terminal_size((wide, 24))), contextlib.redirect_stdout(out):
                talk.rows(Now="nothing was changed in any of them, and nothing will be before you say so.", If_yes="each gets one small file.")
            lines = out.getvalue().splitlines()
            self.assertTrue(all(len(x) <= max(40, min(wide, 78)) for x in lines), lines)
            self.assertTrue(lines[0].startswith("  Now:      nothing"))
            self.assertTrue(lines[-1].startswith("  If yes:   each") or lines[-1].startswith(" " * 12))


    def test_no_wait_is_silent_and_keys_pressed_before_a_question_do_not_answer_it(self):
        # On a real terminal, as the owner has it: arrow keys while it works, and then the answer.
        import pty
        import select
        code = """if 1:
            import contextlib, io, sys, time
            sys.path.insert(0, %r)
            from standards_ci import talk
            with talk.Beat():
                talk.say("begins"); time.sleep(1.2)
                print("ASKED", talk.typed("Which one:"))
                with talk.Work("Giving each its file", 3) as w, contextlib.redirect_stdout(io.StringIO()) as out:
                    w.say("static", 1); print("kept"); time.sleep(0.5)
                assert out.getvalue() == "kept\\n", out.getvalue()
                with talk.Work("Copying"):
                    time.sleep(0.3); talk.say("said meanwhile"); time.sleep(0.2)
                talk.say("ends")
        """ % str(ROOT / "ci")
        pid, fd = pty.fork()
        if not pid:
            os.environ["TERM"] = "xterm"
            os.environ.pop("NO_COLOR", None)
            os.execv(sys.executable, [sys.executable, "-c", code])
        text, pressed, answered = "", False, False
        while select.select([fd], [], [], 20)[0]:
            try:
                got = os.read(fd, 65536)
            except OSError:
                break
            if not got:
                break
            text += got.decode(errors="replace")
            if not pressed and "Working" in text:
                pressed = bool(os.write(fd, b"\x1b[A\x1b[B\n"))
            if not answered and "Which one:" in text:
                answered = bool(os.write(fd, b"static\n"))
        self.assertEqual(os.waitpid(pid, 0)[1], 0, text)
        self.assertIn("Working…", text)
        self.assertIn("ASKED static", text)
        self.assertIn("[1/3] static", text, "it moves on the terminal, though what is printed is collected")
        self.assertRegex(text, r"\x1b\[Jx?.*said meanwhile", "and nothing is written into the line that moves")


if __name__ == "__main__":
    unittest.main()
