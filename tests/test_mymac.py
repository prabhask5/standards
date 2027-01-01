"""The owner's own Mac: what may be asked for there, and what of the bridge needs no Mac. All of it on one is
TestTheMac in dashboard/mac_test.go."""

import contextlib
import http.server
import io
import json
import os
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "ci"))
from standards_ci import hired, mymac  # noqa: E402

bridge = mymac.bridge()


class TheList(unittest.TestCase):
    def test_what_may_be_asked_for(self):
        for line in ("iphone on", "iphone open http://localhost:3000/a?b=c", "iphone open https://example.com", "iphone open http://localhost:3000/a --home-screen", "iphone open lantern://lamp/3", "iphone tap Add", "iphone tap #draft", "iphone tap 201 771.5",
                     "iphone type hello", "iphone swipe up", "iphone swipe 2 400 300 400", "iphone home", "iphone night", "iphone text accessibility-large", "iphone motion less", "iphone signal off", "iphone picture a.png",
                     "iphone record a.mp4", "iphone record a.mp4 12", "iphone screen", "iphone app build", "iphone app open", "iphone app open three-lamps --still", "iphone app close", "iphone app log", "iphone app crashes",
                     "iphone app notice Title Text", "iphone app notice Title Text lantern://x", "iphone app tests", "iphone app tests ScreenTests/Walk/test()", "pnpm install", "npm run build -- --x", "node server.js", "up 3000", "show 3000", "open 3000", "get dist .qa/a.png"):
            self.assertEqual(bridge.wrong(line.split(" ")), "", line)

    def test_nothing_else(self):
        for line in ("bash -c ls", "sh", "/bin/ls", "python3 x.py", "iphone", "iphone erase", "iphone open", "iphone open file:///etc/passwd", "iphone open http://example.com", "iphone open https://192.168.1.1 --home-screen", "iphone open lantern://lamp --home-screen", "iphone open https://example.com --anything", "iphone open http://192.168.1.1", "iphone open https://192.168.1.1",
                     "iphone open https://router.local", "iphone open https://nas.home", "iphone open http://localhost.example.com", "iphone open http://localhost@192.168.1.1/", "iphone open javascript:alert(1)", "iphone open tel:911", "iphone tap",
                     "iphone tap 1 2 3", "iphone swipe around", "iphone text huge", "iphone picture ../a.png", "iphone picture /tmp/a.png", "iphone record a.mp4 999", "iphone record a.mov", "iphone app", "iphone app run", "iphone app open ../x",
                     "iphone app tests ; ls", "iphone app notice only", "up 80", "up 3000 4000", "show 22", "open x", "get /etc/passwd", "get ../other", "get -T/etc/passwd", "reach github.com", "reach registry.npmjs.org", "xcodebuild", "xcrun simctl list"):
            self.assertNotEqual(bridge.wrong(line.split(" ")), "", line)
        for odd in (None, [], "iphone on", ["iphone", 3], ["pnpm", "a\0b"], ["node", "x" * 5000], ["pnpm"] * 50):
            self.assertNotEqual(bridge.wrong(odd), "")

    def test_a_new_word_waits_for_the_owner(self):
        self.assertIn("not said yes", bridge.wrong(["get", "dist"], allowed=[w for w in bridge.LIST if w != "get"]))

    def test_variables(self):
        self.assertEqual(bridge.wrong(["pnpm", "dev"], {"PORT": "3000", "NEXT_PUBLIC_API": "http://localhost:4000"}), "")
        for name in ("DYLD_INSERT_LIBRARIES", "HTTPS_PROXY", "STANDARDS_FOLDER", "path", "A B"):
            self.assertNotEqual(bridge.wrong(["pnpm", "dev"], {name: "x"}), "", name)
        self.assertNotEqual(bridge.wrong(["iphone", "on"], {"A": "x"}), "")


class Tools(unittest.TestCase):
    def test_the_version_a_checkout_names(self):
        for version, wanted, does in (("24.13.0", "24", True), ("24.13.0", "v24.13.0", True), ("24.13.0", ">=22", True), ("24.13.0", ">=22 <24", False), ("24.13.0", "22.x || 24.x", True), ("24.13.0", "^24.14.0", False), ("24.13.0", "~24.13", True), ("23.1.0", "^22.0.0", False),
                                      ("24.13.0", "24.1", False), ("10.2.0", ">10.1.9", True)):
            self.assertEqual(bridge.fits(version, wanted), does, f"{version} {wanted}")
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(bridge.named(d), ("", ""))
            Path(d, "package.json").write_text(json.dumps({"packageManager": "pnpm@12.21.0+sha512.abc", "engines": {"node": ">=22", "pnpm": "9"}}))
            self.assertEqual(bridge.named(d), (">=22", "12.21.0"))
            Path(d, ".node-version").write_text("24.13.0\n")
            self.assertEqual(bridge.named(d), ("24.13.0", "12.21.0"))
            Path(d, "package.json").write_text("[")
            self.assertEqual(bridge.named(d), ("24.13.0", ""))


class Watching(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_nexts_server_looks_by_itself_unless_the_app_says_how_often(self):
        with tempfile.TemporaryDirectory() as d:
            server = Path(d, "node_modules/next/dist/server/dev/hot-reloader-turbopack.js")
            server.parent.mkdir(parents=True)
            server.write_text("module.exports = (config) => { let o; return {\n  pollIntervalMs: (o = config.watchOptions) == null ? void 0 : o.pollIntervalMs\n} };\n")
            Path(d, "polls.js").write_text(bridge.POLLS)
            js = f"const f=require({json.dumps(str(server))});console.log(f({{}}).pollIntervalMs,f({{watchOptions:{{pollIntervalMs:7}}}}).pollIntervalMs,process.env.CHOKIDAR_USEPOLLING)"
            said = subprocess.run(["node", "-e", js], env={"PATH": os.environ["PATH"], "NODE_OPTIONS": f'--require="{d}/polls.js"'}, capture_output=True, text=True)
            self.assertEqual(said.stdout, "2000 7 true\n", said.stderr)


def binary(kind=2, room=200, linker=True, more=b""):
    """The smallest thing with the shape of a Mach-O binary: a segment with one section, a loader and one library."""
    lib = struct.pack("<IIIIII", 0xC, 56, 24, 2, 0, 0) + b"/usr/lib/libSystem.B.dylib\0".ljust(32, b"\0")
    load = struct.pack("<III", 0xE, 32, 12) + b"/usr/lib/dyld\0".ljust(20, b"\0") if linker else b""
    size = 152 + len(load) + len(lib) + len(more)
    section = b"__text".ljust(16, b"\0") + b"__TEXT".ljust(16, b"\0") + struct.pack("<QQIIIIIIII", 0, 4, 32 + size + room, 0, 0, 0, 0, 0, 0, 0)
    segment = struct.pack("<II", 0x19, 152) + b"__TEXT".ljust(16, b"\0") + struct.pack("<QQQQIIII", 0, 0, 0, 0, 5, 5, 1, 0) + section
    commands = segment + load + lib + more
    return struct.pack("<IiiIIIII", 0xFEEDFACF, 0x0100000C, 0, kind, 2 + bool(load) + bool(more), len(commands), 0, 0) + commands + b"\0" * room + b"CODE"


class TheIPhoneThatSaysNothing(unittest.TestCase):
    """It is on, and what is on its screen cannot be asked. No Mac: `axe` and `simctl` are played."""

    BLIND = "Error: No translation object returned for simulator. This means you have likely specified a point onscreen that is invalid"

    def setUp(self):
        self.did, self.blind, self.clock, self.starts, self.state = [], True, 0.0, 0.0, "Booted"
        at = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, at)

        def sim(*args, **_):
            self.did.append(" ".join(args[:2]))
            if args[:3] == ("list", "-j", "devices"):
                return json.dumps({"devices": {"ios": [{"udid": "one", "state": self.state}]}})
            if args[:3] == ("list", "-j", "devicetypes"):
                return json.dumps({"devicetypes": []})
            if args[0] == "bootstatus" and self.did.count("bootstatus one") >= self.sees_after:
                self.blind = False
            return ""

        def run(args, **_):
            if self.clock < self.starts:
                return subprocess.CompletedProcess(args, 1, "", "Error: Simulator one is still starting")
            fails = self.blind and args[1] != "displays"
            return subprocess.CompletedProcess(args, 1 if fails else 0, "" if fails else "[]", self.BLIND if fails else "")

        def sleep(s):
            self.clock += s
        for of, name, by in ((bridge, "sim", sim), (bridge, "axe", lambda: "axe"), (bridge, "log", lambda *_: None), (bridge.subprocess, "run", run),
                             (bridge.time, "sleep", sleep), (bridge.time, "time", lambda: self.clock), (bridge, "AT", at)):
            p = mock.patch.object(of, name, by)
            p.start()
            self.addCleanup(p.stop)
        self.one = bridge.Session(mock.Mock(phones={}), "0123456789")
        self.one.udid, self.one.name = "one", "iPhone 18 Pro"
        self.sees_after = 99

    def test_it_is_started_again_until_it_says_what_is_on_its_screen(self):
        self.sees_after = 1
        self.assertTrue(self.one.wakes())
        self.assertEqual(self.did, ["shutdown one", "bootstatus one"])
        self.assertLess(self.clock, 120)
        self.assertTrue(self.one.wakes())
        self.assertEqual(len(self.did), 2, "one that says it is left alone")

    def test_one_that_was_turned_off_behind_its_back_is_turned_on_again(self):
        self.blind, self.one.on = False, True
        self.one.turn_on()
        self.assertNotIn("bootstatus one", self.did)
        self.state = "Shutdown"
        self.one.turn_on()
        self.assertEqual(self.did.count("bootstatus one"), 1)

    def test_one_that_is_still_starting_is_waited_for(self):
        self.blind, self.starts = False, 280.0
        self.assertTrue(self.one.wakes())
        self.assertEqual(self.did, [])

    def test_one_that_never_stops_starting_is_left_alone_and_not_waited_for_all_day(self):
        self.starts = 9999.0
        self.assertFalse(self.one.wakes())
        self.assertEqual(self.did, [])
        self.assertLess(self.clock, 700)

    def test_one_that_never_does_is_said_in_words_with_what_helps(self):
        self.assertFalse(self.one.wakes())
        self.assertEqual(self.did.count("shutdown one"), 2)
        with self.assertRaises(bridge.Blind) as e:
            self.one.screen()
        self.assertIn("ten minutes, which turns it off, then `iphone on`", str(e.exception))
        self.assertNotIn("translation", str(e.exception))

    def tried(self, *outcomes):
        """The trial's phone, each turn of which ends as told. The rows it adds."""
        rows, turns = [], iter(outcomes)

        def taps(_, __):
            now = next(turns)
            if isinstance(now, Exception):
                raise now
            return now
        mac = mock.Mock(phones={}, **{"apps_on.return_value": False})
        mac.forgets = lambda: bridge.Bridge.forgets(mac)
        bridge.write("base.json", {"udid": "old", "is": ["kind", "ios"]})
        with mock.patch.object(bridge.Session, "taps", taps), mock.patch.object(bridge.Session, "finish", lambda s: None), \
                mock.patch.object(bridge, "newest", lambda: ({"identifier": "kind"}, {"identifier": "ios"})):
            bridge.Bridge.tries_phone(mac, lambda name, ok, says="": rows.append((name, ok, says)))
        return rows

    def test_the_trial_makes_a_new_one_where_a_copy_says_nothing(self):
        rows = self.tried(bridge.Blind("nothing"), 41.0)
        self.assertEqual([r[:2] for r in rows], [("An iPhone", True), ("Safari, and a tap", True)])
        self.assertIn("delete old", self.did)

    def test_the_trial_says_so_where_a_new_one_says_nothing_either(self):
        rows = self.tried(bridge.Blind("nothing"), bridge.Blind("nothing at all"))
        self.assertEqual(rows, [("An iPhone that is tapped", False, "nothing at all")])

    def test_another_trouble_does_not_take_the_kept_one_away(self):
        self.assertEqual(self.tried(bridge.Bad("a tap did nothing"))[0][1:], (False, "a tap did nothing"))
        self.assertNotIn("delete old", self.did)


class TheIPhone(unittest.TestCase):
    def test_the_newest_on_the_newest_ios_that_has_one(self):
        kind = lambda name: {"identifier": name.replace(" ", "-"), "name": name}
        types = [kind(x) for x in ("iPhone 17 Pro", "iPhone 18", "iPhone 18 Pro", "iPhone 18 Pro Max", "iPhone Duo", "iPhone SE", "iPad Air")]
        ios = lambda version, *names: {"version": version, "supportedDeviceTypes": [kind(n) for n in names]}
        # (As Xcode 27.2 says it: an iOS for the one iPhone that came with it stands before the one for all.)
        both = [ios("27.2", "iPhone Duo"), ios("27.2", "iPhone 17 Pro", "iPhone 18", "iPhone 18 Pro"), ios("27.0", "iPhone 17 Pro")]
        self.assertEqual([x.get("name", x.get("version")) for x in bridge.best(both, types)], ["iPhone 18 Pro", "27.2"])
        self.assertIs(bridge.best(both, types)[1], both[1])
        self.assertEqual(bridge.best([ios("26.4")], types)[0]["name"], "iPhone 18 Pro", "an old Xcode does not say which")
        self.assertIsNone(bridge.best(both[:1], types))


class TheLock(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d)

    def libraries(self, data, at=0):
        n, _ = struct.unpack_from("<II", data, at + 16)
        out, seen = [], at + 32
        for _ in range(n):
            cmd, length = struct.unpack_from("<II", data, seen)
            if cmd == 0xC:
                out.append(data[seen + 24:seen + length].rstrip(b"\0").decode())
            seen += length
        return out

    def test_a_binary_loads_it(self):
        for kind in (2, 6, 8):
            f = self.d / "App"
            f.write_bytes(binary(kind))
            self.assertTrue(bridge.with_lock(f))
            once = f.read_bytes()
            self.assertEqual(self.libraries(once), ["/usr/lib/libSystem.B.dylib", "@executable_path/standards-lock.dylib"])
            self.assertTrue(once.endswith(b"CODE") and len(once) == len(binary(kind)))
            bridge.with_lock(f)
            self.assertEqual(f.read_bytes(), once)  # (twice is once)

    def test_each_part_of_one_for_two_processors(self):
        one = binary()
        first, second = 4096, 8192
        f = self.d / "App"
        f.write_bytes((struct.pack(">II", 0xCAFEBABE, 2) + struct.pack(">IIIII", 0x0100000C, 0, first, len(one), 12) + struct.pack(">IIIII", 0x01000007, 3, second, len(one), 12)).ljust(first, b"\0") + one.ljust(second - first, b"\0") + one)
        self.assertTrue(bridge.with_lock(f))
        for at in (first, second):
            self.assertIn("@executable_path/standards-lock.dylib", self.libraries(f.read_bytes(), at))

    def test_what_it_cannot_be_put_into_is_refused(self):
        f = self.d / "App"
        for data, why in ((binary(room=8), "no room"), (binary(linker=False), "without macOS's loader"), (b"\xce\xfa\xed\xfe" + b"\0" * 40, "cannot be put into")):
            f.write_bytes(data)
            with self.assertRaisesRegex(bridge.Bad, why):
                bridge.with_lock(f)

    def test_other_files_are_let_alone(self):
        f = self.d / "Info.plist"
        for data in (b"<?xml", b"", b"\xca\xfe\xba\xbe\0\0\0\x34" + b"\0" * 60):
            f.write_bytes(data)
            self.assertFalse(bridge.with_lock(f))
            self.assertEqual(f.read_bytes(), data)

    def test_the_rules_close_a_link_where_the_folder_was(self):
        home = self.d / "home"
        home.mkdir()
        os.symlink("/etc", self.d / "session")
        self.assertIn(f'(subpath "{self.d}/session")', bridge.rules([str(self.d / "session")]))
        self.assertNotIn('(subpath "/etc")', bridge.rules([str(self.d / "session")]))


class TheCommand(unittest.TestCase):
    def test_its_options_come_before_the_command(self):
        self.assertEqual(mymac._apart(["run", "mymac", "--serve", "3000", "--", "pnpm", "dev"]), (["run", "mymac", "--serve", "3000"], ["pnpm", "dev"]))
        self.assertEqual(mymac._apart(["run", "mymac", "node", "--version"]), (["run", "mymac"], ["node", "--version"]))
        self.assertTrue(mymac.asked(["machine", "run", "mymac", "--", "x"]) and mymac.asked(["machine", "show", "mymac", "3000"]))
        self.assertFalse(mymac.asked(["machine", "run", "--", "mymac"]))

    def test_nothing_goes_there_without_its_word_and_a_wrong_one_goes_nowhere(self):
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            self.assertEqual(mymac.guarded(lambda: mymac.run(HERE, ["bash", "-c", "ls"])), 3)
        self.assertIn("not on the list", said.getvalue())

    def test_a_command_that_prints_nothing_is_still_heard_of(self):
        clock, said = [0.0], io.StringIO()
        answers = [{"begun": True, "came": None, "output": "", "next": 0, "lost": 0, "place": None}] * 10 + [{"begun": True, "came": {"code": 0}, "output": "", "next": 0, "lost": 0, "place": None}]

        def ask(*_, **__):
            clock[0] += 20
            return answers.pop(0)
        one = types.SimpleNamespace(ask=ask, keep=lambda **_: None)
        with mock.patch.object(mymac.time, "monotonic", lambda: clock[0]), contextlib.redirect_stderr(said):
            self.assertEqual(mymac.ended(one, 1, args=["iphone", "on"]), {"code": 0})
        self.assertEqual([line.split(" s.")[0] for line in said.getvalue().splitlines()], [f"  at work on the Mac, and quiet for {s}" for s in (20, 60, 140)])

    def test_the_mac_gets_the_files_and_no_history(self):
        with tempfile.TemporaryDirectory() as d:
            root, sent = Path(d, "it"), []
            git = lambda *a, at=root: subprocess.run(["git", "-c", "user.name=alex", "-c", "user.email=alex@example.com", *a], cwd=at, check=True, capture_output=True, text=True).stdout.strip()
            root.mkdir()
            git("init", "-q", "-b", "main")
            Path(root, "old").write_text("a secret of long ago")
            git("add", "-A"), git("commit", "-qm", "one")
            Path(root, "old").unlink()
            Path(root, "a").write_text("1")
            git("add", "-A"), git("commit", "-qm", "two")
            Path(root, "b").write_text("not committed")
            Path(root, ".gitignore").write_text(".env\n")
            Path(root, ".env").write_text("FAKE")

            class One:
                is_ = {"sent": []}
                def __init__(self): self.root = root
                def ask(self, method, path, data, **_): sent.append(Path(data).read_bytes())
                def work(self, **x): self.commit = x["commit"]; return 1
                def keep(self, **more): self.is_.update(more)
            was, hired.finished = hired.finished, lambda *_: {"code": 0}
            self.addCleanup(setattr, hired, "finished", was)
            one, there = One(), Path(d, "there")
            subprocess.run(["git", "init", "-q", "--bare", there], check=True)
            for n, want in enumerate([[".gitignore", "a", "b"], [".gitignore", "a", "b", "c"]]):
                mymac.send(one)
                Path(d, "bundle").write_bytes(sent[-1])
                ref = git("bundle", "list-heads", "../bundle").split()[1]
                git("fetch", "-q", "../bundle", f"{ref}:refs/x{n}", at=there)
                self.assertEqual(git("ls-tree", "--name-only", one.commit, at=there).split(), want)
                Path(root, "c").write_text("later")
            self.assertEqual(git("rev-list", "--count", one.commit, at=there), "2")
            self.assertNotIn("old", git("log", "--name-only", "--format=", one.commit, at=there).split())
            mymac.send(one), mymac.send(one)
            self.assertEqual(len(sent), 2)  # (nothing new is not sent)


class Post(http.server.BaseHTTPRequestHandler):
    """The dashboard's pipe (dashboard/pipe.go): two heaps of letters, and each side fetches its own."""

    def do_POST(self):
        mine = self.headers["Authorization"].split()[1]
        letter = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        out = b""
        with self.changed:
            if "put" in self.path:
                self.heaps["here" if mine == "mac" else "mac"].append(letter)
                self.changed.notify_all()
            else:
                self.waiting[mine] += 1
                self.changed.wait_for(lambda: self.heaps[mine], 20)
                self.waiting[mine] -= 1
                out = b"".join(self.heaps[mine])
                self.heaps[mine].clear()
        self.send_response(200)
        self.send_header("X-Pipe", "one")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *_):
        pass


class TunnelsSideBySide(unittest.TestCase):
    """Several ports of one checkout at once, with the pipe of the bridge at both ends."""

    def setUp(self):
        self.post = type("ItsPost", (Post,), {"heaps": {"mac": [], "here": []}, "changed": threading.Condition(), "waiting": {"mac": 0, "here": 0}})
        at = self.serves(self.post)
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.one = types.SimpleNamespace(file=Path(folder, "it.json"), is_={"dashboard": at, "id": "x", "secret": "here"})
        # The Mac: what it calls goes through its own pipe, and a server of its own is at `theirs`.
        self.mac = types.SimpleNamespace(ended=False, ports={}, hand=threading.RLock(), at=lambda x: f"/hooks/machines/x{x}", where=lambda p: p)
        self.mac.bridge = types.SimpleNamespace(home=bridge.Dashboard(at, "mac"))
        self.mac.pipe = bridge.Pipe(self.mac)
        self.mac.ports[0] = "show"  # (so that it does not go away by itself)
        self.addCleanup(setattr, self.mac, "ended", True)

    def serves(self, what):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), what)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    def says(self, word):
        """A server that answers with its word. Its port."""
        listens = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listens.close)

        def door():
            with contextlib.suppress(OSError):
                while True:
                    c, _ = listens.accept()
                    c.sendall(word.encode())
                    c.close()
        threading.Thread(target=door, daemon=True).start()
        return listens.getsockname()[1]

    def heard(self, c):
        c.settimeout(10)
        out = b""
        with contextlib.suppress(OSError):
            while data := c.recv(100):
                out += data
        c.close()
        return out.decode()

    def called_from_the_mac(self, there):
        a, b = socket.socketpair()
        threading.Thread(target=self.mac.pipe.dials, args=(b, there), daemon=True).start()
        return self.heard(a)

    def tunnels(self):
        t = mymac.Tunnels(self.one)
        self.addCleanup(t.end)
        return t

    def tunnel(self, word, there, here):
        t = self.tunnels()
        t.begin(word, there, here)
        return t

    def test_each_port_reaches_its_own_server_and_goes_on_when_the_first_ends(self):
        first, second = self.tunnel("show", 5001, self.says("one")), self.tunnel("show", 5002, self.says("two"))
        self.assertEqual([self.called_from_the_mac(p) for p in (5001, 5002) * 5], ["one", "two"] * 5)
        self.assertTrue(first.side and not second.side, "one of them has the pipe")
        first.end()
        self.assertEqual(self.post.waiting["here"] - bool(second.side), 0, "a question that is left open would take what is for the next")
        until = time.monotonic() + 10
        while not second.side and time.monotonic() < until:
            time.sleep(0.05)
        self.assertEqual([self.called_from_the_mac(p) for p in (5002, 5002, 5001)], ["two", "two", ""])

    def test_a_server_of_the_mac_is_had_here_beside_a_port_that_is_shown(self):
        theirs = self.says("theirs")
        with socket.create_server(("127.0.0.1", 0)) as s:
            here = s.getsockname()[1]
        self.mac.ports[theirs] = "open"
        self.tunnel("show", 5001, self.says("one"))
        second = self.tunnel("open", theirs, here)
        self.assertEqual(self.heard(socket.create_connection(("127.0.0.1", here))), "theirs")
        self.assertEqual(self.called_from_the_mac(5001), "one")
        second.end()
        time.sleep(0.6)
        self.assertFalse(bridge.answers(here))

    def test_one_that_was_killed_is_forgotten(self):
        self.tunnel("show", 5001, 1)
        (self.one.file.with_suffix(".tunnels") / "gone.json").write_text(json.dumps({"word": "show", "there": 5002, "here": 2, "pid": 2 ** 22 + 1}))
        self.assertEqual([t["there"] for t in self.tunnels().all()], [5001])

    def test_one_in_the_background_ends_when_it_is_told_to(self):
        """A shell has what it starts with `&` ignore the signal of Ctrl-C."""
        code = f"""
import sys, time, types
sys.path.insert(0, {str(HERE / "ci")!r})
from pathlib import Path
from standards_ci import mymac
one = types.SimpleNamespace(file=Path({str(self.one.file)!r}), is_={self.one.is_!r}, keep=lambda **_: None, work=lambda **_: 1,
                            ask=lambda *_, **__: {{"came": None, "output": "eA=="}})
mymac.session, mymac.begins, mymac.ended = lambda _: one, lambda *_, **__: 1, lambda *_: time.sleep(60)
sys.exit(mymac.shares(Path("."), "show", {self.says("one")}))
"""
        p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_IGN))
        self.addCleanup(p.kill)
        self.assertIn("until this is stopped", p.stdout.readline())
        p.send_signal(signal.SIGINT)
        self.assertEqual(p.wait(15), 0)
        p.stdout.close()
        self.assertEqual(self.tunnels().all(), [])


# AXe as the bridge asks it what is at a point: `THINGS` are what a page shows.
AXE = """#!/usr/bin/env python3
import json, re, sys
print("ready", flush=True)
for line in sys.stdin:
    px, py = map(int, re.search(r"--point (\\d+),(\\d+)", line).groups())
    at = next((t for t in THINGS if t[1] <= px <= t[1] + t[3] and t[2] <= py <= t[2] + t[4]), None)
    n = {"type": "Text", "AXLabel": at[0], "frame": dict(zip(("x", "y", "width", "height"), (at[1] - at[5], at[2] - at[6], *at[3:5]) if at[5:] else at[1:]))} if at else {}
    print(json.dumps({"data": {"result": n}}), flush=True)
"""


class WhatAPageShows(unittest.TestCase):
    def read(self, *things, screen=(402, 874)):
        with tempfile.TemporaryDirectory() as d:
            axe = Path(d, "axe")
            axe.write_text(AXE.replace("THINGS", repr(things)))
            axe.chmod(0o755)
            with mock.patch.object(bridge, "axe", lambda: str(axe)):
                return [c[1] for c in bridge.Session.pages(types.SimpleNamespace(udid="FAKE"), [("Application", "Safari", "", "", 0, 0, *screen)])]

    def test_a_page_that_is_only_a_heading(self):
        self.assertEqual(self.read(("From the session", 8, 80, 250, 38)), ["From the session"])

    def test_a_page_that_is_one_line_in_the_middle_or_at_the_end(self):
        self.assertEqual(self.read(("404", 180, 610, 42, 24)), ["404"])
        self.assertEqual(self.read(("Made here", 8, 800, 90, 24)), ["Made here"])

    def test_a_page_with_more_is_read_from_the_top(self):
        self.assertEqual(self.read(("Title", 8, 80, 250, 38), ("Add", 8, 140, 90, 50), ("0 times", 8, 210, 100, 26)), ["Title", "Add", "0 times"])

    def test_what_floats_over_a_field_that_fills_the_page(self):
        bar = [("Demo", 153, 250, 43, 38), ("Journeys", 218, 250, 64, 38), ("Exit", 298, 250, 48, 38)]
        self.assertEqual(self.read(*bar, ("Your thought", 24, 189, 354, 458), ("Print it", 24, 692, 354, 58)), ["Your thought", "Demo", "Journeys", "Exit", "Print it"])

    def test_a_sheet_of_ios_says_places_of_its_own(self):
        """As Safari's Share does: each thing says where it is on the sheet, which begins 480 further down."""
        things = [("Options", 116, 558, 92, 36, 9, 481), ("News", 29, 610, 82, 120, 9, 481), ("Copy", 29, 731, 82, 134, 9, 481), ("View More", 292, 731, 82, 134, 9, 481)]
        with tempfile.TemporaryDirectory() as d:
            axe = Path(d, "axe")
            axe.write_text(AXE.replace("THINGS", repr(things)))
            axe.chmod(0o755)
            with mock.patch.object(bridge, "axe", lambda: str(axe)):
                got = {c[1]: c[4:] for c in bridge.Session.pages(types.SimpleNamespace(udid="FAKE"), [("Application", "Safari", "", "", 0, 0, 402, 874)], "View More")}
        self.assertEqual(set(got), {t[0] for t in things})
        for name, x, y, w, h, *_ in things:
            self.assertTrue(x < got[name][0] + w / 2 < x + w and y < got[name][1] + h / 2 < y + h, f"{name} would be tapped beside it: {got[name]}")

    def test_nothing_is_nothing(self):
        self.assertEqual(self.read(), [])


class Start(unittest.TestCase):
    def test_it_says_how_the_mac_stands_now_and_not_how_it_did_when_the_session_began(self):
        one = mock.Mock(title="A Mac", is_={"list": ["node"], "apps": False})
        for answer, off in (({"hinders": "", "apps": True, "list": ["node", "iphone app"]}, False), ({"hinders": "", "apps": False}, True), ({"hinders": ""}, True)):
            one.ask.return_value, said = answer, io.StringIO()
            with mock.patch.object(mymac, "session", return_value=one), contextlib.redirect_stdout(said):
                mymac._does(HERE, mock.Mock(what="start"))
            self.assertEqual("iPhone apps are off there" in said.getvalue(), off, answer)


class ToTheHomeScreen(unittest.TestCase):
    """A page with its keyboard up, as Feed is: put away, it may come back."""

    def walk(self, *screens):
        """What was pressed, where each press finds the next of these screens."""
        left, pressed = [*screens, ["Add"], ["Feed"]], []
        s = bridge.Session(types.SimpleNamespace(phones={}, tells=lambda: None), "one")

        def presses(*names, wait=20):
            here = left.pop(0)
            it = next((n for n in names if n in here), None)
            if not it:
                raise bridge.Bad(f"{names[0]} is not on the screen")
            pressed.append(it)
            return it

        s.presses, s.opens = presses, lambda url: None
        s.all = lambda: [("TextField", "", "Feed", ""), ("Button", "Add", "", "")] if "Add to Home Screen" in pressed and "Add" not in pressed else [("Button", "Print it", "", ""), ("Button", "Paper", "", "")]
        with mock.patch.object(bridge.time, "sleep"):
            self.assertIn("Feed is on the Home Screen", s.to_home("https://example.com"))
        return pressed

    def test_the_menu_is_there_at_once(self):
        self.assertEqual(self.walk(["MoreMenuButton"], ["Share"], ["View More"], ["Add to Home Screen"]), ["MoreMenuButton", "Share", "View More", "Add to Home Screen", "Add", "Feed"])

    def test_the_keyboard_comes_back(self):
        self.assertEqual(self.walk(["Done"], ["Done"], ["MoreMenuButton"], ["Share"], ["Add to Home Screen"])[:3], ["Done", "Done", "MoreMenuButton"])

    def test_it_comes_back_over_the_menu(self):
        self.assertEqual(self.walk(["MoreMenuButton"], ["Done"], ["Done"], ["MoreMenuButton"], ["Share"], ["Add to Home Screen"])[:4], ["MoreMenuButton", "Done", "MoreMenuButton", "Share"])

    def test_a_page_safari_does_not_add_is_said(self):
        with self.assertRaisesRegex(bridge.Bad, "MoreMenuButton is not on the screen"):
            self.walk(["x"], ["x"], ["x"], ["x"])


class Room(unittest.TestCase):
    """No more of the disk than its owner allows."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for name, to in {"AT": d.name, "HOME": d.name, "scratch": lambda word: [], "log": lambda *_: None}.items():
            p = mock.patch.object(bridge, name, to)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(bridge, "weighs", lambda *all_: sum(self.gb.get(n, 0) for n in {os.path.basename(f) for f in all_}) if all_[0] != d.name else self.tools + sum(self.gb[i] for i in self.b.sessions))
        p.start()
        self.addCleanup(p.stop)
        self.gb, self.tools = {}, 2
        self.b = bridge.Bridge({"address": "http://localhost", "key": "FAKE", "allowed": []})
        self.b.tells = self.b.look = lambda: None
        self.b.set = {"disk": 10}

    def session(self, id_, gb, ago=600, **more):
        s = self.b.sessions[id_] = bridge.Session(self.b, id_, "alex/" + id_)
        s.asked, self.gb[id_] = time.time() - ago, gb
        for k, v in more.items():
            setattr(s, k, v)
        return s

    def room(self):
        self.b.measures()
        self.b.makes_room()
        return self.b.goes, self.b.full

    def test_under_it_everything_stays(self):
        self.session("one", 4)
        self.assertEqual(self.room(), ([], False))

    def test_whoever_was_not_there_for_longest_goes_and_no_more_than_has_to(self):
        self.session("old", 4, ago=9000)
        self.session("older", 3, ago=90000)
        self.session("new", 5, ago=300)
        self.assertEqual(self.room(), (["older", "old"], False))  # (14 GB: without the older one it is 11)
        for id_ in ("older", "old"):
            self.b.sessions.pop(id_)
        self.assertEqual(self.room(), ([], False))

    def test_what_is_in_use_stays_and_nothing_new_begins(self):
        self.session("on", 9, on=True)
        self.session("works", 3, taking=1)
        self.assertEqual(self.room(), ([], True))

    def test_one_that_was_there_just_now_is_waited_for_before_anything_is_stopped(self):
        p = mock.Mock(spec=["pid"])
        works = self.session("works", 5, taking=1, running={1: p})
        works.stop = mock.Mock()
        self.session("now", 5, ago=20)
        self.assertEqual(self.room(), ([], True))
        works.stop.assert_not_called()

    def test_what_fills_it_is_stopped_and_hears_why(self):
        p, small = mock.Mock(), mock.Mock()
        big = self.session("big", 9, taking=1, running={3: p, 4: threading.Event()})
        other = self.session("small", 1, taking=1, running={1: small})
        big.stop, other.stop = mock.Mock(), mock.Mock()
        self.assertEqual(self.room(), ([], True))
        big.stop.assert_called_once_with(3)
        other.stop.assert_not_called()
        self.assertIn("its owner allows 10", p.why)

    def test_a_dashboard_that_says_no_limit_has_none(self):
        self.b.set = {}
        self.session("one", 900)
        self.assertEqual(self.room(), ([], False))


class NoCI(unittest.TestCase):
    def test_a_run_of_ci_is_refused_before_anything_is_asked(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}), \
                mock.patch.object(mymac.hired, "ask") as asks, mock.patch.object(mymac.hired, "_shows") as shows, \
                self.assertRaisesRegex(mymac.hired.Refused, "no run of CI"):
            mymac.session(Path(d))
        self.assertFalse(asks.called or shows.called)

    def test_the_owners_mac_is_no_runner(self):
        for f in [*(HERE / ".github/workflows").glob("*.yml"), *(HERE / "templates").rglob("*.yml")]:
            self.assertNotIn("self-hosted", f.read_text(), f.name)


if __name__ == "__main__":
    unittest.main()
