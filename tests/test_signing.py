"""Signing iPhone apps against stand-ins for Apple, the page and GitHub (ARCHITECTURE.md § iPhone apps). The Mac's own
codesign signs in tests/iphone/hello.py; here a stand-in for it keeps what it was told."""

import contextlib
import io
import json
import os
import plistlib
import shutil
import sys
import tempfile
import unittest
import zipfile
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "ci"), str(ROOT / "tests/fakes/iphone")]
import appstore as fake  # noqa: E402
from standards_ci import appstore, iphone, signing  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent / "fakes"))
import somebodys  # noqa: E402

PHONE = "00008150-0011223344556677"
A, B, C = "a" * 40, "b" * 40, "c" * 40


def setUpModule():
    for p in somebodys.settings():
        p.start()
        unittest.addModuleCleanup(p.stop)


def built(folder: Path, **about) -> bytes:
    """An app as the pipeline hands it over: a widget inside, a framework, and a link."""
    app = folder / "App.app"
    shutil.rmtree(app, ignore_errors=True)
    for at, part in ((app, ""), (app / "PlugIns/Widgets.appex", "Widgets")):
        at.mkdir(parents=True)
        declared = iphone.App("Notes", "notes", passkeys="notes", rights=["nfc"], opens=["notes"])
        (at / "Info.plist").write_bytes(plistlib.dumps({**iphone.info(declared, part), "CFBundleIdentifier": "x", "CFBundleExecutable": part or "App"}))
        (at / (part or "App")).write_text("machine code")
    (app / "Frameworks/Core.framework").mkdir(parents=True)
    (app / "Frameworks/Core.framework/Core").write_text("more")
    (app / iphone.ABOUT).write_text(json.dumps({**iphone.about(declared), **about}))
    file = folder / "app.zip"
    file.unlink(missing_ok=True)
    with zipfile.ZipFile(file, "w") as z:
        for f in sorted(app.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(folder))
        link = zipfile.ZipInfo("App.app/Frameworks/Latest")
        link.external_attr = 0o120777 << 16
        z.writestr(link, "Core.framework")
    return file.read_bytes()


class Page:
    """The dashboard, as far as signing sees it."""
    origin = "https://ci.example.com"

    def __init__(self, app: bytes):
        self.files = {"new": app}
        self.told: list[dict] = []
        self.signed: list[tuple[dict, bytes]] = []
        self.build = 0
        self.work = {"phones": [{"id": "p1", "udid": PHONE, "name": "iPhone 18 Pro", "state": "new"}], "wanted": [], "apps": [self.app()]}

    def app(self, id_="notes", number=1):
        return {"id": id_, "number": number, "repo": f"alex/{id_}", "name": id_.title(), "ended": False, "builds": 0, "versions": [], "previews": [], "built": [self.main(A)]}

    def main(self, commit, pull=0, file="new"):
        return {"pull": pull, "commit": commit, "title": "Lines" if pull else None, "notes": [], "file": file, "sha": sha256(self.files[file]).hexdigest()}

    def call(self, method, path, body=None, about=None, to=None):
        if path == "work":
            return json.loads(json.dumps(self.work))
        if path == "number":
            self.build += 1
            return {"build": self.build}
        if path == "told":
            self.told.append(json.loads(body))
        if path.startswith("file/"):
            to.write_bytes(self.files[path[5:]])
        if path == "signed":
            self.signed.append((about, body))
            name = f"signed{len(self.signed)}"
            self.files[name] = body
            app = next(a for a in self.work["apps"] if a["id"] == about["app"])
            if not about.get("pull"):
                app["versions"] = [v for v in app["versions"] if v["version"] != about["version"]] + [{"file": name, "sha": sha256(body).hexdigest(), "gone": 0, "at": 0, **{k: about[k] for k in ("version", "build", "commit", "ends", "notes", "phones")}}]
                app["built"] = [b for b in app["built"] if b["commit"] != about["commit"]]
        return {}

    def tell(self, **said):
        self.call("POST", "told", json.dumps(said).encode())

    def troubles(self):
        return [t["making"]["trouble"]["title"] for t in self.told if t.get("making", {}).get("trouble")]


class Hub:
    """GitHub, as far as signing asks it."""

    def __init__(self):
        self.tags = {"notes": {}}
        self.pulls = {}
        self.commits = []

    def get(self, path, **_):
        repo = path.split("/")[2]
        if "/git/matching-refs/" in path:
            return [{"ref": f"refs/tags/iphone-v{v}", "object": {"type": "commit", "sha": c}} for v, c in self.tags.get(repo, {}).items()] + [{"ref": "refs/tags/iphone-vlast", "object": {"type": "commit", "sha": A}}]
        if "/compare/" in path:
            return {"commits": [{"sha": c} for c in self.commits]}
        if path.endswith("/pulls"):
            return [p for p in self.pulls.values() if p.get("commit") == path.split("/")[4]]
        return self.pulls[int(path.rpartition("/")[2])]

    def every(self, path, *_):
        return [{"filename": f} for f in self.pulls[int(path.split("/")[4])]["files"]]

    def call(self, method, path, body=None):
        self.tags[path.split("/")[2]][body["ref"].removeprefix("refs/tags/iphone-v")] = body["sha"]
        return {}


class Signing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = fake.openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256").decode()
        cls.key = fake.openssl("genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048").decode()

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.now = datetime.now(timezone.utc)
        self.apple = fake.AppStore(self.api, lambda: self.now)
        self.addCleanup(shutil.rmtree, self.apple.dir, True)
        self.server = fake.serve(self.apple)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.page, self.hub = Page(built(self.dir)), Hub()
        self.hub.tags["notes"] = {"1.0.0": A}
        for p in (mock.patch.object(signing.github, "get", self.hub.get), mock.patch.object(signing.github, "every", self.hub.every), mock.patch.object(signing.github, "call", self.hub.call),
                  mock.patch.dict(os.environ, {"PATH": f"{ROOT / 'tests/fakes/iphone/bin'}{os.pathsep}{os.environ['PATH']}", "STANDARDS_PAUSE": "0"})):
            p.start()
            self.addCleanup(p.stop)

    def sign(self, key=None, days=0):
        self.log = []
        self.now = datetime.now(timezone.utc) + timedelta(days=days)
        folder = Path(tempfile.mkdtemp(dir=self.dir))
        s = signing.Signer(self.page, appstore.Apple("issuer", "KEY1", key or self.api, f"http://127.0.0.1:{self.server.server_address[1]}"), self.key, folder, today=datetime.now(timezone.utc).date() + timedelta(days=days), say=self.log.append)
        with mock.patch.object(appstore, "datetime", mock.Mock(wraps=datetime, now=lambda _z=None: self.now)):
            try:
                s.run()
                s.done()
            finally:
                s.keys.forget()
        self.assertEqual([f for f in folder.rglob("*") if f.suffix in (".p12", ".keychain-db") or f.name == "key.pem"], [])
        for p in self.page.work["phones"]:
            p["state"] = next((x["state"] for t in reversed(self.page.told) for x in t.get("phones", []) if x["id"] == p["id"]), p["state"])
        return s.events

    def inside(self, ipa: bytes, part="") -> tuple[dict, dict]:
        """What the signed app says it is, and what it is signed with."""
        to = Path(tempfile.mkdtemp(dir=self.dir))
        file = to / "x.ipa"
        file.write_bytes(ipa)
        at = signing.unpack(file, to / "x")
        self.assertTrue((at / "Frameworks/Latest").is_symlink())
        at = at / f"PlugIns/{part}.appex" if part else at
        return plistlib.loads((at / "Info.plist").read_bytes()), plistlib.loads(json.loads((at / "_CodeSignature/said.json").read_text())["rights"].encode())

    # ---- An app -------------------------------------------------------------------------------------

    def test_a_first_version_from_nothing(self):
        events = self.sign()
        self.assertEqual([(e["is"], e.get("version")) for e in events], [("version", "1.0.0"), ("phone", None)])
        about, ipa = self.page.signed[0]
        self.assertEqual((about["app"], about["version"], about["build"], about["bundle"], about["phones"]), ("notes", "1.0.0", 1, f"{iphone.prefix()}.notes", ["p1"]))
        self.assertIn("GET issuer", self.apple.asked)  # codesign needs it beside the certificate
        self.assertEqual(about["ends"], (datetime.now(timezone.utc).date() + timedelta(days=365)).isoformat())
        info, rights = self.inside(ipa)
        self.assertEqual((info["CFBundleIdentifier"], info["CFBundleShortVersionString"], info["CFBundleVersion"], info["StandardsPreview"], info["StandardsKey"], info["StandardsUpdates"]),
                         (f"{iphone.prefix()}.notes", "1.0.0", "1", 0, about["key"], "https://ci.example.com/hooks/apps/u/notes"))
        self.assertEqual([g["CFBundleURLSchemes"] for g in info["CFBundleURLTypes"]], [[f"{iphone.prefix()}.notes"], ["notes"]])
        self.assertEqual((rights["aps-environment"], rights["application-identifier"]), ("production", f"{fake.TEAM}.{iphone.prefix()}.notes"))
        widget, its = self.inside(ipa, "Widgets")
        self.assertEqual(widget["CFBundleIdentifier"], f"{iphone.prefix()}.notes.widgets")
        self.assertEqual(its["keychain-access-groups"], rights["keychain-access-groups"])
        self.assertNotIn("aps-environment", its)
        steps = [t["making"]["step"] for t in self.page.told if t.get("making")]
        self.assertEqual(steps, sorted(steps))
        self.assertEqual([p["state"] for t in self.page.told for p in t.get("phones", [])], ["signing", "ready"])

    def test_nothing_is_done_twice(self):
        self.sign()
        self.apple.asked.clear()
        self.assertEqual(self.sign(), [])
        self.assertEqual(self.apple.asked, ["GET devices"])
        # And what is there at Apple is used again for the next version.
        self.page.work["apps"][0]["built"] = [self.page.main(B)]
        self.hub.tags["notes"]["1.1.0"] = B
        self.sign()
        self.assertEqual([a for a in self.apple.asked if not a.startswith("GET")], [])

    def test_the_notes_are_the_pull_requests_that_changed_the_app(self):
        self.sign()
        self.page.work["apps"][0]["built"] = [self.page.main(B)]
        self.page.work["apps"][0]["previews"] = [{"pull": 4, "state": "open", "version": None}]
        self.hub.tags["notes"]["1.1.0"] = B
        self.hub.commits = [C, B]
        self.hub.pulls = {3: {"number": 3, "title": "A server thing", "merged_at": "x", "commit": C, "files": ["main.go"], "state": "closed"}, 4: {"number": 4, "title": "Fix the keyboard", "merged_at": "x", "commit": B, "files": ["ios/App/Home.swift"], "state": "closed"}}
        self.sign()
        self.assertEqual(self.page.signed[-1][0]["notes"], [{"text": "Fix the keyboard", "pull": 4, "fix": True}])
        self.assertIn({"pull": {"app": "notes", "pull": 4, "state": "merged", "version": "1.1.0"}}, self.page.told)

    def test_a_preview_is_a_previews_whatever_it_says_it_is(self):
        self.page.work["wanted"] = [{"app": "notes", "pull": 41}]
        self.page.work["apps"][0]["built"].append(self.page.main(C, 41))
        self.sign()
        about, ipa = self.page.signed[0]
        info, rights = self.inside(ipa)
        self.assertEqual((about["pull"], info["CFBundleIdentifier"], info["CFBundleDisplayName"], info["StandardsPreview"]), (41, f"{iphone.prefix()}.notes.preview", "Notes #41", 41))
        self.assertEqual([g["CFBundleURLSchemes"] for g in info["CFBundleURLTypes"]], [[f"{iphone.prefix()}.notes.preview"], []])
        self.assertEqual(rights["keychain-access-groups"], [f"{fake.TEAM}.{iphone.prefix()}.notes.preview.shared"])
        self.assertIn({"unwanted": {"app": "notes", "what": {"pull": 41}}}, self.page.told)
        self.assertEqual(self.page.signed[1][0]["version"], "1.0.0")

    def test_going_back_is_a_higher_number_with_the_older_code(self):
        self.sign()
        self.page.files["second"] = built(self.dir, name="Notes") + b""
        self.page.work["apps"][0]["built"] = [self.page.main(B, file="second")]
        self.hub.tags["notes"]["1.1.0"] = B
        self.sign()
        self.page.work["wanted"] = [{"app": "notes", "back": "1.0.0"}]
        events = self.sign()
        self.assertEqual([(e["is"], e["version"], e["commit"], e["notes"]) for e in events], [("back", "1.1.1", A, ["1.0.0 again"])])
        self.assertEqual(self.hub.tags["notes"]["1.1.1"], A)
        self.assertGreater(self.page.signed[-1][0]["build"], self.page.signed[-2][0]["build"])

    # ---- A year -------------------------------------------------------------------------------------

    def test_a_year_goes_by(self):
        """Looked at every day for two years: signed again 45 days before its end each time, with a certificate that
        was renewed by itself, and never a day on which it does not open."""
        self.sign()
        done = []
        with mock.patch.object(self.apple, "let_in", lambda _h: True):
            for day in range(1, 730):
                today = datetime.now(timezone.utc).date() + timedelta(days=day)
                newest = self.page.work["apps"][0]["versions"][0]
                left = (date.fromisoformat(newest["ends"]) - today).days
                self.assertGreater(left, 40, day)
                if signing.due(self.page.work["apps"][0], self.hub.tags["notes"], ["p1"], today):
                    done += [(day, e["is"], e["version"]) for e in self.sign(days=day)]
        self.assertEqual(done, [(320, "renew", "1.0.0"), (640, "renew", "1.0.0")])
        self.assertEqual(len(self.apple.things["certificates"]), 3)

    def test_an_iphone_that_is_added_gets_every_app(self):
        self.page.work["apps"].append({**self.page.app("other", 2)})
        self.page.files["other"] = built(self.dir, id="other")
        self.page.work["apps"][1]["built"] = [self.page.main(A, file="other")]
        self.hub.tags["other"] = {"1.0.0": A}
        self.sign()
        self.page.work["phones"].append({"id": "p2", "udid": "00008150-9999888877776666", "name": "iPhone 19", "state": "new"})
        self.apple.told["checking"] = True
        self.assertEqual(self.sign(), [])
        self.assertEqual(self.page.work["phones"][1]["state"], "checking")
        next(d for d in self.apple.things["devices"].values() if d["attributes"]["name"] == "iPhone 19")["attributes"]["status"] = "ENABLED"
        events = self.sign()
        self.assertEqual([(e["is"], e.get("app")) for e in events], [("phones", "notes"), ("phones", "other"), ("phone", None)])
        self.assertEqual(self.page.work["phones"][1]["state"], "ready")
        self.assertEqual(self.page.signed[-1][0]["phones"], ["p1", "p2"])

    def test_a_shared_app_is_signed_for_whoever_has_it_and_the_others_are_not(self):
        self.page.work["phones"] += [{"id": "sam", "udid": "00008150-9999888877776666", "name": "iPhone 17", "state": "ready"}]
        self.page.work["apps"][0].update(phones=["p1", "sam"], mine=["p1"])
        self.page.work["apps"].append({**self.page.app("other", 2), "phones": ["p1"], "mine": ["p1"]})
        self.page.files["other"] = built(self.dir, id="other")
        self.page.work["apps"][1]["built"] = [self.page.main(A, file="other")]
        self.hub.tags["other"] = {"1.0.0": A}
        self.sign()
        self.assertEqual({a["app"]: a["phones"] for a, *_ in self.page.signed}, {"notes": ["p1", "sam"], "other": ["p1"]})
        self.assertEqual(self.sign(), [], "nothing is left to do")
        both, mine = [{"id": "p1"}, {"id": "sam"}], [{"id": "p1"}]
        self.assertEqual(signing.whose(self.page.work["apps"][0], both, "mine"), mine)  # what a pull request makes of it
        self.assertEqual(signing.whose({}, both), both)  # a dashboard from before sharing

    def test_a_version_that_was_withdrawn_is_signed_for_nobody(self):
        version = lambda v, commit, gone, phones: {"version": v, "commit": commit, "gone": gone, "file": v, "sha": v, "phones": phones, "notes": [], "ends": "2027-12-01"}
        app = {"ended": False, "built": [], "versions": [version("1.5.0", B, True, ["p1"]), version("1.4.0", A, False, ["p1"])]}
        due = lambda *phones, day="2027-01-01": [(d["why"], d["version"]) for d in signing.due(app, {"1.4.0": A, "1.5.0": B}, [*phones], date.fromisoformat(day))]
        self.assertEqual(due("p1", "sam"), [("phones", "1.4.0")])
        self.assertEqual((due("p1"), due("p1", day="2027-11-20")), ([], [("renew", "1.4.0")]))
        app["versions"][1]["gone"] = True
        self.assertEqual(due("p1", "sam"), [])

    # ---- When something goes wrong ------------------------------------------------------------------

    def test_one_app_that_fails_never_holds_up_another(self):
        self.page.files["wrong"] = built(self.dir, id="evil")
        self.page.work["apps"].insert(0, {**self.page.app("other", 2), "built": [self.page.main(A, file="wrong")]})
        self.hub.tags["other"] = {"1.0.0": A}
        events = self.sign()
        self.assertEqual([(e["is"], e["number"]) for e in events], [("trouble", 2), ("version", 1)])
        self.assertEqual(self.page.troubles(), ["It can’t be signed as it was built"])

    def test_apple_wants_something(self):
        self.sign()
        self.page.work["apps"][0]["built"] = [self.page.main(B)]
        self.hub.tags["notes"]["1.1.0"] = B
        self.apple.told["terms"] = True
        self.assertEqual([e["title"] for e in self.sign()], ["Apple wants new terms accepted"])
        said = next(t["apple"]["trouble"] for t in self.page.told if t.get("apple"))
        self.assertEqual((said["title"], said["link"]), ("Apple wants new terms accepted", {"name": "developer.apple.com", "url": "https://developer.apple.com/account"}))
        self.page.work["apple"] = {"trouble": said}
        self.apple.told.clear()
        self.assertEqual([e["version"] for e in self.sign()], ["1.1.0"])
        self.assertIn({"apple": {"trouble": None}}, self.page.told)

    def test_without_a_key_the_page_says_so_once_and_no_mac_is_asked_for(self):
        said = lambda: [t["apple"]["trouble"] and t["apple"]["trouble"]["title"] for t in self.page.told if "trouble" in t.get("apple", {})]
        self.assertEqual((signing.looks(self.page, False), said()), ("", ["Apple’s key is missing"]))
        self.page.work["apple"] = {"trouble": signing.NO_KEY}
        self.assertEqual((signing.looks(self.page, False), len(said())), ("", 1))
        self.assertEqual((signing.looks(self.page, True), said()[1:]), ("an iPhone was added", [None]))
        self.page.work.update(phones=[], apple=None)
        self.assertEqual((signing.looks(self.page, False), len(said())), ("", 2), "nobody has an iPhone here, so nobody waits")

    def test_the_dashboard_gets_the_key_for_notifications_and_only_where_it_has_another(self):
        self.page.work.update(phones=[], apps=[])
        got, call = [], self.page.call
        self.page.call = lambda method, path, body=None, *a, **k: got.append(json.loads(body)) or {} if path == "push-key" else call(method, path, body, *a, **k)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            for has, mine, key, due, sent in (
                (None, "PUSH123456", "FAKE-key", False, None),  # a dashboard from before
                ("", "", "", False, None), ("", "none", "", False, None), ("own", "PUSH123456", "FAKE-key", False, None),
                ("", "PUSH123456", "FAKE-key", True, {"id": "PUSH123456", "team": "TEAM123456", "key": "FAKE-key"}), ("PUSH123456", "PUSH123456", "FAKE-key", False, None),
                ("OLD1234567", "PUSH123456", "FAKE-key", True, {"id": "PUSH123456", "team": "TEAM123456", "key": "FAKE-key"}), ("PUSH123456", "none", "", True, {}), ("", "PUSH123456", "", True, {"id": "PUSH123456", "team": "TEAM123456", "key": "missing"}),
                ("refused", "PUSH123456", "FAKE-key", False, None),  # it came, and was none: not every hour
            ):
                self.page.work.update(push="" if has == "refused" else has, push_refused="PUSH123456" if has == "refused" else "")
                got.clear()
                with mock.patch.dict(os.environ, {"APPLE_PUSH_KEY_ID": mine, "APPLE_PUSH_KEY": key, "APPLE_TEAM_ID": "TEAM123456"}):
                    self.assertEqual(bool(signing.looks(self.page, True)), due, (has, mine))
                    signing.bring_push_key(self.page)
                self.assertEqual(got, [] if sent is None else [sent], (has, mine))
        self.assertNotIn("FAKE-key", out.getvalue())

    def test_the_membership_is_a_year_long(self):
        at = date(2026, 12, 26)
        self.assertEqual([signing.renews(d, at) for d in ("2027-01-19", "2025-12-27", "2025-12-26", "2024-02-29", "", "soon")], ["2027-01-19", "2026-12-27", "2026-12-26", "2027-02-28", "", ""])

    def test_what_fails_for_a_moment_is_tried_three_times(self):
        runs, waits = [], []

        def run(signer):
            runs.append(1)
            signer.events = [{"is": "trouble", "again": len(runs) < 3}] if len(runs) < 4 else []
            signer.failed = 1
            return 1

        env = {k: "FAKE" for k in ("APPLE_ISSUER", "APPLE_KEY_ID", "APPLE_KEY", "APPLE_SIGNING_KEY")}
        with mock.patch.dict(os.environ, {**env, "APPLE_MEMBERSHIP": "2020-01-19"}), mock.patch.object(signing.Signer, "run", run), mock.patch.object(signing, "there", return_value=self.page), \
                mock.patch.object(signing.time, "sleep", waits.append), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(signing.main(), 0)
        self.assertEqual((len(runs), waits), (3, [0, 60, 300]))
        self.assertRegex(self.page.told[-1]["apple"]["membership"], r"^20\d\d-01-19$")

    def test_a_right_apple_does_not_give_is_named(self):
        self.apple.told["no"] = ["NFC_TAG_READING"]
        self.sign()
        self.assertEqual(self.page.troubles(), ["Apple has to allow nfc tag reading"])

    def test_a_key_that_was_revoked(self):
        self.assertEqual([e["title"] for e in self.sign(key=self.key if False else fake.openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256").decode())], ["Apple refuses the key"])
        self.assertEqual(self.page.signed, [])

    def test_a_moment_without_apple_is_waited_out(self):
        self.apple.told["down"] = 2
        self.assertEqual([e["is"] for e in self.sign()], ["version", "phone"])

    def test_what_arrives_broken_or_reaches_out_is_not_signed(self):
        self.page.work["apps"][0]["built"][0]["sha"] = "0" * 64
        self.sign()
        self.assertEqual(self.page.troubles(), ["Signing did not finish"])
        for name, content, mode in (("../evil", "x", 0o100644), ("App.app/out", "../../../../etc/passwd", 0o120777)):
            file = self.dir / "evil.zip"
            with zipfile.ZipFile(file, "w") as z:
                i = zipfile.ZipInfo(name)
                i.external_attr = mode << 16
                z.writestr(i, content)
            with self.assertRaises(signing.Broken):
                signing.unpack(file, Path(tempfile.mkdtemp(dir=self.dir)))

    def test_no_app_is_named_in_the_log(self):
        self.page.files["wrong"] = b"not a zip"
        self.page.work["apps"].append({**self.page.app("secret", 2), "built": [self.page.main(A, file="wrong")]})
        self.hub.tags["secret"] = {"1.0.0": A}
        self.sign()
        self.assertTrue(self.log)
        for line in self.log:
            self.assertNotRegex(line, r"(?i)notes|secret|alex")


class Dressed(unittest.TestCase):
    def test_a_version_from_before_loses_its_steps_and_a_preview_keeps_them(self):
        for what, there in (({"version": "1.0.0"}, False), ({"pull": 7}, True)):
            with tempfile.TemporaryDirectory() as d:
                at = Path(d) / "App.app"
                at.mkdir()
                (at / "steps.json").write_text("[]")
                (at / "Info.plist").write_bytes(plistlib.dumps({}))
                signing.dress(at, iphone.App("Notes", "notes"), {**what, "build": 1, "updates": "", "key": "", "ends": ""})
                self.assertEqual((at / "steps.json").exists(), there)


class Numbers(unittest.TestCase):
    def test_the_next_version(self):
        self.assertEqual(signing.next_version({}), "1.0.0")
        self.assertEqual(signing.next_version({"1.9.0": A, "1.10.1": B}), "1.11.0")
        self.assertEqual(signing.next_version({"1.9.0": A, "1.10.1": B}, "patch"), "1.10.2")

    def test_a_right_with_a_star_covers_the_names_under_it(self):
        self.assertTrue(signing.allowed(["T.io.example.notes.shared"], ["T.*"]))
        self.assertFalse(signing.allowed(["X.io.example"], ["T.*"]))
        self.assertTrue(signing.allowed(["webcredentials:x"], "*"))
        self.assertFalse(signing.allowed("development", "production"))


if __name__ == "__main__":
    unittest.main()
