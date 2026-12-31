"""`standards machine` as whoever hires one sees it (docs/machines.md). The command, the dashboard and the machine's
side together are tried in dashboard/line_test.go; here is what happens before a machine's first word."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ci"))
import standards  # noqa: E402
from standards_ci import door, github, hired  # noqa: E402

BEGIN = hired._begin


class Asked(unittest.TestCase):
    """GitHub has not given it yet, and the dashboard has never heard of it."""

    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        env = mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.home.name})
        env.start()
        self.addCleanup(env.stop)
        self.runs, self.asked, self.cancelled = {7: "queued"}, 0, []
        self.answers = [hired.Lost("there is no such machine")]
        self.one().keep(dashboard="https://ci.example.com", id="m1", secret="FAKE", repo="alex/atlas", run=7, sent=[])
        for name, does in (("ask", self.dashboard), ("_begin", self.begin)):
            p = mock.patch.object(hired, name, does)
            p.start()
            self.addCleanup(p.stop)
        for name, does in (("get", self.run_of), ("call", lambda method, path, *a: self.cancelled.append(path))):
            p = mock.patch.object(github, name, does)
            p.start()
            self.addCleanup(p.stop)

    def one(self):
        return hired.One(Path(self.home.name), "macos")

    def dashboard(self, *_a, **_kw):
        said = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(said, Exception):
            raise said
        return said

    def run_of(self, path):
        return {"status": self.runs[int(path.rpartition("/")[2])]}

    def begin(self, one, say, *_how):
        self.asked += 1
        one.keep(dashboard="https://ci.example.com", id="m2", secret="FAKE", repo="alex/atlas", run=8, sent=[])
        return True

    ready = {"is": "2", "going": [], "stands": {"state": "ready", "tools": {}}}

    def test_a_second_command_goes_on_with_the_one_that_waits(self):
        self.answers = [hired.Lost("none"), self.ready]
        said = []
        self.assertEqual(hired.start(self.one(), said.append)["stands"]["state"], "ready")
        self.assertEqual((self.asked, self.one().is_["run"]), (0, 7))
        self.assertIn("actions/runs/7", said[0])

    def test_one_github_gave_up_on_is_asked_for_anew(self):
        self.runs[7] = "completed"
        self.answers = [hired.Lost("none"), self.ready]
        hired.start(self.one(), lambda _t: None)
        self.assertEqual((self.asked, self.one().is_["run"]), (1, 8))

    def test_one_that_came_late_is_let_get_ready(self):
        clock = [0.0]
        is_ = lambda n, state: {"is": str(n), "going": [], "stands": {"state": state, "tools": {}}}
        late = [is_(0, "asked"), is_(1, "asked"), is_(2, "starting"), is_(3, "starting")]

        def dashboard(*_a, **_kw):
            clock[0] += 12 * 60  # (it came after 24 minutes, and has an iPhone to turn on)
            return self.answers.pop(0)
        with mock.patch.object(hired.time, "monotonic", lambda: clock[0]), mock.patch.object(hired, "ask", dashboard):
            self.answers = [*late[1:], self.ready]
            self.assertEqual(hired._ready(self.one(), late[0], lambda _t: None)["stands"]["state"], "ready")
            self.answers = [*late[1:], is_(4, "starting"), is_(5, "starting")]
            with self.assertRaisesRegex(hired.Refused, "not ready after 20 minutes"):
                hired._ready(self.one(), late[0], lambda _t: None)
            self.answers = [is_(n, "asked") for n in range(1, 5)]
            with self.assertRaisesRegex(hired.Refused, "gave no machine"):
                hired._ready(self.one(), late[0], lambda _t: None)

    def test_one_that_was_there_and_is_gone_is_not_waited_for(self):
        self.answers = [self.ready, hired.Lost("gone")]
        self.assertTrue(self.one().stands())
        self.assertIsNone(self.one().stands())  # its run may say so a little later
        self.assertEqual(self.one().is_, {})

    def test_what_is_said_of_it_meanwhile(self):
        out, bad = io.StringIO(), io.StringIO()
        with redirect_stdout(out):
            for system in ("linux", "macos"):
                now = hired.One(Path(self.home.name), system).stands()
                print(system, now and now["stands"]["state"])
        self.assertEqual(out.getvalue(), "linux None\nmacos asked\n")
        with redirect_stderr(bad), self.assertRaisesRegex(hired.Refused, "not ready yet"):
            hired.get(self.one(), ["x"], Path(self.home.name))

    def test_an_older_dashboard_is_not_taken_for_one_with_other_services(self):
        self.answers = [{"room": True, "why": ""}]
        with mock.patch.object(github, "get", lambda _p: {"private": False, "default_branch": "main", "full_name": "alex/atlas"}), \
                mock.patch.object(github, "here", lambda _r: "alex/atlas"), mock.patch.object(hired, "dashboard", lambda: "https://ci.example.com"):
            for on, long in (("", True), ("freestyle", False)):
                with self.assertRaisesRegex(hired.Refused, "older one"):
                    BEGIN(self.one(), lambda _t: None, on, long)

    def test_one_that_may_have_begun_is_kept_in_mind_and_a_refused_one_is_not(self):
        root = Path(self.home.name)
        for words in (["init", "-q"], ["remote", "add", "origin", str(root / "hub")], ["init", "-q", "--bare", str(root / "hub")]):
            subprocess.run(["git", *words], cwd=root, check=True)
        one = self.one()
        one.before.write_text("the one before")
        for answer, kept in ((hired.No("private"), False), (hired.Refused("no answer"), True)):
            self.answers = [answer]
            with mock.patch.object(hired, "dashboard", lambda: "https://ci.example.com"), self.assertRaises(hired.Refused):
                hired._away(self.one(), lambda _t: None, "freestyle", False, {"full_name": "alex/atlas"})
            self.assertEqual((bool(self.one().is_.get("on")), self.one().before.read_text()), (kept, "the one before"))

    def test_a_mac_is_waited_for_a_few_minutes_and_stays_asked_for(self):
        waits = {"is": "1", "place": {"n": 2, "of": 3, "since": "2027-01-04T10:00:00Z", "for": ["atlas waits for the next one"]}, "stands": {"state": "queued"}}
        self.answers = [waits]
        with mock.patch.dict(hired.PATIENCE, macos=0.5), self.assertRaisesRegex(hired.Later, "Go on with other work.*atlas|atlas.*Go on with other work") as e:
            hired.start(self.one(), lambda _t: None)
        self.assertIn("mymac", str(e.exception))
        self.assertEqual((self.one().is_["run"], self.cancelled), (7, []))
        self.answers = [waits, self.ready]  # the same command, once there is one
        self.assertEqual(hired.start(self.one(), lambda _t: None, most=60)["stands"]["state"], "ready")
        self.assertEqual(self.asked, 0)

    def test_whoever_says_how_long_waits_that_long(self):
        for words, most in (([], None), (["--wait", "10m"], 600), (["--wait", "0m"], 0)):
            with mock.patch.object(hired, "run", return_value=0) as ran:
                self.assertEqual(standards.main(["--root", str(ROOT), "machine", "run", "--mac", *words, "--", "true"]), 0)
            self.assertEqual(ran.call_args.kwargs["most"], most)

    def test_stop_takes_it_out_of_the_queue(self):
        hired.stop(self.one())
        self.assertEqual(self.cancelled, ["repos/alex/atlas/actions/runs/7/cancel"])
        self.assertEqual(self.one().is_, {})


class Shown(unittest.TestCase):
    """That it may be done here is a name in the repository, which only somebody can push who may write there."""

    def push(self, refuses):
        with tempfile.TemporaryDirectory() as d:
            top = Path(d)
            git = lambda *a, at=top: subprocess.run(["git", *a], cwd=at, capture_output=True, text=True, check=True).stdout  # noqa: E731
            git("init", "-q", "--bare", "there.git")
            hook = top / "there.git/hooks/update"
            hook.write_text(f'#!/bin/sh\ncase "$1" in {refuses}) exit 1 ;; esac\n')
            hook.chmod(0o755)
            git("init", "-q", "here")
            git("remote", "add", "origin", str(top / "there.git"), at=top / "here")
            try:
                _, id_, session = hired._shows(SimpleNamespace(root=top / "here"), "alex/harbor")
            except hired.Refused as e:
                return str(e)
            return git("for-each-ref", "--format=%(refname)", at=top / "there.git").strip().replace(f"{id_}-{session}", "X")

    def test_a_branch_shows_it_where_a_session_may_push_nothing_else(self):
        self.assertEqual(self.push("refs/nothing"), "refs/standards/machines/X")
        self.assertEqual(self.push("refs/standards/*"), "refs/heads/standards/run-machine-X")
        self.assertIn("needs the right to push to alex/harbor", self.push("*"))


class Desk(unittest.TestCase):
    """`standards join` and the like: shown to the dashboard, done by it (dashboard/desk_test.go)."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root, self.asked, self.answer = Path(d.name) / "harbor", [], {"says": "It is done"}
        hub = Path(d.name) / "hub.git"
        for words in (["init", "-q", "--bare", str(hub)], ["init", "-q", str(self.root)], ["-C", str(self.root), "remote", "add", "origin", str(hub)]):
            subprocess.run(["git", *words], check=True)
        self.names = lambda: subprocess.run(["git", "-C", str(hub), "for-each-ref", "--format=%(refname)"], capture_output=True, text=True).stdout.split()
        self.real = hired.ask
        for p in (mock.patch.object(github, "here", lambda _r: "alex/harbor"), mock.patch.object(hired, "dashboard", lambda: "https://ci.example.com"),
                  mock.patch.object(hired, "ask", self.dashboard), mock.patch.dict(os.environ, {"STANDARDS_TOKEN": "", "XDG_STATE_HOME": d.name})):
            p.start()
            self.addCleanup(p.stop)

    def dashboard(self, method, url, token="", data=None, carried=True):
        self.assertEqual(carried, not token)  # (a token is never left in a repository)
        self.asked.append((method, url, token, json.loads(data), self.names()))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def does(self, *words):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as bad:
            code = standards.main(["--root", str(self.root), *words])
        return code, out.getvalue(), bad.getvalue()

    def test_a_repository_joins(self):
        self.assertEqual(self.does("join")[:2], (0, "It is done\n"))
        method, url, token, said, names = self.asked[0]
        self.assertEqual((method, token, said["repository"], said["do"]), ("POST", "", "alex/harbor", "join"))
        self.assertEqual(names, [f"refs/standards/machines/{url.split('/')[-2]}-{said['session']}"])
        code, _, bad = self.does("join", "atlas")
        self.assertEqual((code, len(self.asked)), (3, 1))
        self.assertIn("this checkout is alex/harbor, not atlas", bad)

    def test_a_new_repository_finds_its_owners_dashboard(self):
        with mock.patch.object(hired, "dashboard", side_effect=hired.Refused("this standard has no dashboard")):
            with mock.patch.object(hired.agents.standard, "fetched", lambda repo: '[dashboard]\naddress = "https://ci.alex.example/"' if repo == "alex/my-standards" else ""):
                self.assertEqual(self.does("join")[0], 0)
            self.assertTrue(self.asked[0][1].startswith("https://ci.alex.example/hooks/"))
            for none in ("", "this is = no = toml"):
                with mock.patch.object(hired.agents.standard, "fetched", lambda _r, none=none: none):
                    self.assertIn("has no dashboard", self.does("join")[2])

    def test_a_no_leaves_nothing_in_the_repository(self):
        self.answer = hired.No("the App may not see alex/harbor yet")
        code, out, bad = self.does("join")
        self.assertEqual((code, out, self.names()), (3, "", []))
        self.assertIn("may not see", bad)
        self.answer = hired.Refused("the dashboard does not answer")  # an older one says a page
        self.assertEqual((self.does("join")[0], self.names()), (3, []))

    def test_the_apps_commands(self):
        for words, do, with_ in ((["apps"], "app", {}), (["try", "#12"], "try", {"pull": 12}), (["send"], "send", {}), (["back", "1.2.0"], "back", {"version": "1.2.0"}),
                                (["people"], "people", {}), (["share", "Sam", "--apps", "harbor, lantern", "--note", "Hi"], "share", {"name": "Sam", "apps": ["harbor", "lantern"], "note": "Hi"}),
                                (["link", "Sam"], "link", {"name": "Sam"}), (["unshare", "Sam"], "unshare", {"name": "Sam"}), (["unshare", "Sam", "--apps", "harbor"], "unshare", {"name": "Sam", "apps": ["harbor"]})):
            self.assertEqual(self.does("iphone", *words)[0], 0)
            self.assertEqual((self.asked[-1][3]["do"], self.asked[-1][3]["with"]), (do, with_))
        self.assertEqual(self.does("iphone", "try", "main")[0], 2)

    def test_with_a_token_nothing_is_pushed(self):
        with mock.patch.dict(os.environ, {"STANDARDS_TOKEN": "st_FAKE", "STANDARDS_DASHBOARD": "https://ci.example.com/"}):
            self.assertEqual(self.does("join")[0], 0)
        self.assertEqual((self.asked[0][1].split("/hooks/")[0], self.asked[0][2], self.asked[0][4]), ("https://ci.example.com", "st_FAKE", []))

    def test_a_token_goes_where_its_owner_said_and_not_where_a_checkout_says(self):
        std, kit = hired.agents.standard, Path(self.root).parent / "kit"
        kit.mkdir()
        (self.root / ".github/workflows").mkdir(parents=True)
        (self.root / ".github/workflows/ci.yml").write_text("    uses: stranger/my-standards/.github/workflows/standards.yml@v2\n")
        files = lambda repo, *_: f'[dashboard]\naddress = "https://ci.{repo.split("/")[0]}.example/"'
        with mock.patch.dict(os.environ, {"STANDARDS_TOKEN": "st_FAKE", "STANDARDS_CONFIG": str(kit / "config")}), mock.patch.object(std, "KIT", kit), mock.patch.object(std, "fetched", files):
            os.environ.pop("STANDARDS_DASHBOARD", None)
            for words in (["join"], ["iphone", "back", "1.0.0"]):
                code, _, bad = self.does(*words)
                self.assertEqual((code, self.asked), (3, []))
                self.assertIn("STANDARDS_DASHBOARD", bad)
            with mock.patch.object(std, "known", lambda: {"repository": "alex/my-standards"}):
                self.assertEqual(self.does("join")[0], 0)
            self.assertTrue(self.asked[0][1].startswith("https://ci.alex.example/hooks/"))
            (kit / "standard.toml").write_text(files("robin/x"))
            self.assertEqual(self.does("join")[0], 0)
            self.assertTrue(self.asked[1][1].startswith("https://ci.robin.example/hooks/"))

    def test_a_token_is_not_left_in_a_repository(self):
        with mock.patch.object(hired.urllib.request, "urlopen", side_effect=OSError("Tunnel connection failed: 403")), mock.patch.object(hired, "over", object()), mock.patch.object(hired, "_over_github") as github_:
            with self.assertRaisesRegex(hired.Refused, "not sent over GitHub"):
                self.real("POST", "https://ci.example.com/hooks/x", "st_FAKE", b"{}", carried=False)
        github_.assert_not_called()


class Request(unittest.TestCase):
    """What `standards machine open` passes on of what a browser sends."""

    def passed(self, said: bytes, host="") -> bytes:
        self.back = []
        return door.request(io.BytesIO(said).read, self.back.append, host)

    def test_it_is_passed_on_whole_and_asks_for_one_answer(self):
        self.assertEqual(self.passed(b"GET /a?b HTTP/1.1\r\nHost: localhost:3000\r\nConnection: keep-alive\r\nAccept: */*\r\n\r\nGET /next"),
                         b"GET /a?b HTTP/1.1\r\nHost: localhost:3000\r\nAccept: */*\r\nConnection: close\r\n\r\n")
        self.assertIn(b"\r\nHost: lamp.example.com\r\n", self.passed(b"GET / HTTP/1.1\r\nhost: x\r\n\r\n", "lamp.example.com"))
        self.assertEqual(self.passed(b""), b"")

    def test_its_body_however_it_is_sent(self):
        self.assertTrue(self.passed(b"POST / HTTP/1.1\r\nContent-Length: 3\r\n\r\na\x00bGET").endswith(b"\r\n\r\na\x00b"))
        chunks = b"3\r\nabc\r\n0\r\n\r\n"
        self.assertTrue(self.passed(b"POST / HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n" + chunks + b"GET").endswith(b"\r\n\r\n" + chunks))
        self.passed(b"POST / HTTP/1.1\r\nExpect: 100-continue\r\nContent-Length: 1\r\n\r\na")
        self.assertEqual(self.back, [b"HTTP/1.1 100 Continue\r\n\r\n"])

    def test_what_cannot_go_through_is_said(self):
        for said, status in ((b"GET / HTTP/1.1\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n", 501), (b"POST / HTTP/1.1\r\nContent-Length: 9000000\r\n\r\n", 413),
                             (b"POST / HTTP/1.1\r\nContent-Length: 5\r\n\r\nab", 400), (b"GET / HTTP/1.1\r\nX: " + b"x" * 70_000, 431)):
            with self.assertRaises(door.Bad) as e:
                self.passed(said)
            self.assertEqual(e.exception.args[0], status)


class Open(unittest.TestCase):
    """`standards iphone open` on a computer that is no Mac."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name) / "notes"
        self.root.mkdir()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(standards.main(["--root", str(self.root), "iphone", "new", "--name", "Notes"]), 0)

    def opened(self, *words, code=0):
        did = []
        with mock.patch.object(sys, "platform", "linux"), mock.patch.object(hired, "command", lambda root, a: did.append(a) or code), redirect_stderr(io.StringIO()) as bad:
            ended = standards.main(["--root", str(self.root), "iphone", "open", *words])
        return ended, did, bad.getvalue()

    def test_a_mac_opens_it_and_the_picture_comes_back(self):
        ended, did, _ = self.opened("empty", "--picture", ".qa/pictures/it's empty.png")
        self.assertEqual((ended, [(a.what, a.mac) for a in did]), (0, [("run", True), ("get", True)]))
        self.assertEqual(did[0].command, ["""standards --root . iphone open empty --picture '.qa/pictures/it'"'"'s empty.png'"""])
        self.assertEqual((did[1].paths, Path(did[1].to).name), ([".qa/pictures/it's empty.png"], "notes"))

    def test_where_there_is_no_mac_it_says_so_and_fetches_nothing(self):
        ended, did, _ = self.opened("--picture", "a.png", code=3)
        self.assertEqual((ended, len(did)), (3, 1))

    def test_a_picture_stays_in_the_repository(self):
        for path in ("/tmp/a.png", "../a.png"):
            self.assertEqual(self.opened("--picture", path)[:2], (2, []))


if __name__ == "__main__":
    unittest.main()
