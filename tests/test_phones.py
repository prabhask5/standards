"""`standards iphone setup`, from nothing to a page that asks for a sign-in: with stand-ins for Apple, Cloudflare and
GitHub, and somebody who types some of it wrong."""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "ci"), str(ROOT / "tests/fakes/iphone")]
import appstore as fake  # noqa: E402

from standards_ci import github, iphone, phones  # noqa: E402

ISSUER = "57246542-96fe-1a63-e053-0824d011072a"


class World(BaseHTTPRequestHandler):
    """Cloudflare's API, and the page behind it."""

    said, apps, policies, secrets, pins, team = [], [], [], {}, [], "alex.cloudflareaccess.com"

    def log_message(self, *_):
        pass

    def answer(self, status, body=None, **head):
        self.send_response(status)
        for k, v in head.items():
            self.send_header(k, v)
        self.end_headers()
        if body is not None:
            self.wfile.write(json.dumps(body).encode())

    def do_GET(self):
        self.do("GET")

    def do_POST(self):
        self.do("POST")

    def do_PUT(self):
        self.do("PUT")

    def do(self, method):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or "null")
        path = self.path.split("?")[0]
        w = World
        if path == "/apps":
            return self.answer(302, Location=f"https://{w.team}/cdn-cgi/access/login") if len(w.secrets) == 2 else self.answer(200, {})
        if self.headers.get("Authorization") != "Bearer FAKE-token":
            return self.answer(403, {"errors": [{"message": "Authentication error"}]})
        w.said.append((method, path, body))
        ok = lambda x: self.answer(200, {"result": x})
        one = path.removeprefix("/accounts/a2/")
        if path == "/accounts":
            return ok([{"id": "a1"}, {"id": "a2"}])
        if path == "/accounts/a1/workers/scripts":
            return ok([{"id": "other"}])
        if one == "workers/scripts":
            return ok([{"id": "other"}, {"id": "127"}])
        if one == "access/organizations":
            return ok({"auth_domain": w.team} if w.team else None)
        if one == "workers/scripts/127/secrets":
            w.secrets[body["name"]] = body["text"]
            return ok({})
        for name, all_ in (("policies", w.policies), ("apps", w.apps), ("identity_providers", w.pins)):
            if one == f"access/{name}":
                if method == "GET":
                    return ok(all_)
                all_.append({"id": f"{name}{len(all_)}", "aud": f"aud{len(all_)}", **body})
                return ok(all_[-1])
            if one.startswith(f"access/{name}/"):
                had = next(x for x in all_ if x["id"] == one.rpartition("/")[2])
                had.update(body)
                return ok(had)
        return self.answer(404, {"errors": [{"message": "no such thing"}]})


class Setup(unittest.TestCase):
    def setUp(self):
        World.said, World.apps, World.policies, World.secrets, World.pins, World.team = [], [], [], {}, [], "alex.cloudflareaccess.com"
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.key = fake.openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256").decode()
        self.apple = fake.AppStore(self.key)
        self.addCleanup(shutil.rmtree, self.apple.dir, True)
        at = fake.serve(self.apple)
        world = ThreadingHTTPServer(("127.0.0.1", 0), World)
        threading.Thread(target=world.serve_forever, daemon=True).start()
        for s in (at, world):
            self.addCleanup(s.server_close)
            self.addCleanup(s.shutdown)
        self.page = f"http://127.0.0.1:{world.server_address[1]}"
        self.file = self.dir / "a folder" / "AuthKey_ABCDE12345.p8"
        self.file.parent.mkdir()
        self.file.write_text(self.key)
        self.kept, self.asked, self.admin, self.sent = {}, [], True, []
        std = iphone.standard()
        std["iphone"]["get"] = self.page
        for p in (mock.patch.object(phones.iphone, "standard", lambda: std), mock.patch.object(github, "get", self.get), mock.patch.object(github, "call", self.call),
                  mock.patch.object(phones.subprocess, "run", self.gh), mock.patch.object(phones, "ask", self.ask),
                  mock.patch.dict(os.environ, {"STANDARDS_APPLE": f"http://127.0.0.1:{at.server_address[1]}", "STANDARDS_CLOUDFLARE_API": self.page, "STANDARDS_PAUSE": "0"})):
            p.start()
            self.addCleanup(p.stop)

    def get(self, path, **_):
        if path.endswith("/secrets"):
            return {"secrets": [{"name": n} for n in self.kept]}
        if path.endswith("deployment-branch-policies"):
            return {"branch_policies": [{"name": b["name"]} for m, p, b in self.sent if p.endswith("deployment-branch-policies")]}
        if path.endswith("APPLE_MEMBERSHIP"):
            if "APPLE_MEMBERSHIP" not in self.kept:
                raise github.Error(404, "Not Found")
            return {"value": self.kept["APPLE_MEMBERSHIP"]}
        if path == "user":
            return {"email": None}
        return {"permissions": {"admin": self.admin}, "default_branch": "main"}

    def call(self, method, path, body=None):
        self.sent.append((method, path, body))
        return {}

    real = staticmethod(phones.subprocess.run)

    def gh(self, args, **how):
        if args[0] != "gh":
            return self.real(args, **how)
        self.kept[args[3]] = how["input"]
        self.asked.append(args)
        return mock.Mock(returncode=0)

    def ask(self, question, hidden=False):
        self.questions.append((question, hidden))
        return self.answers.pop(0)

    def run_(self, *answers, again=False):
        self.answers, self.questions = list(answers), []
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = phones.setup(again)
        self.out, self.err = out.getvalue(), err.getvalue()
        return code

    GOOD = [ISSUER, None, "December 26, 2027", "FAKE-token", "Alex@example.com"]

    def good(self):
        return [str(self.file).replace(" ", "\\ ") if a is None else a for a in self.GOOD]

    def test_from_nothing_to_a_page_with_a_sign_in(self):
        self.assertEqual(self.run_(*self.good()), 0, self.out + self.err)
        self.assertEqual(self.answers, [])
        self.assertEqual({k: v for k, v in self.kept.items() if k != "APPLE_SIGNING_KEY"}, {"APPLE_ISSUER": ISSUER, "APPLE_KEY_ID": "ABCDE12345", "APPLE_KEY": self.key, "APPLE_MEMBERSHIP": "2027-12-26"})
        self.assertIn("BEGIN PRIVATE KEY", self.kept["APPLE_SIGNING_KEY"])
        self.assertTrue(all("--env" in a for a in self.asked if a[1] == "secret"))
        self.assertEqual([(m, p.rpartition("/")[2]) for m, p, _ in self.sent], [("PUT", "iphone"), ("POST", "deployment-branch-policies"), ("POST", "dispatches")])
        host = self.page.removeprefix("http://")
        self.assertEqual([(a["domain"], [p["id"] for p in a["policies"]]) for a in World.apps], [(f"{host}/apps/demo", ["policies1"]), (f"{host}/apps", ["policies0"])])
        self.assertEqual([(p["decision"], p["include"]) for p in World.policies], [("allow", [{"email": {"email": "alex@example.com"}}]), ("bypass", [{"everyone": {}}])])
        self.assertEqual(World.secrets, {"ACCESS_TEAM": "https://alex.cloudflareaccess.com", "ACCESS_AUD": "aud1"})
        self.assertEqual([h for q, h in self.questions if "token" in q], [True])
        for secret in ("FAKE-token", self.key, self.kept["APPLE_SIGNING_KEY"]):
            self.assertNotIn(secret, self.out + self.err + json.dumps([a for a in self.asked]))

    def test_the_second_time_nothing_is_asked(self):
        self.run_(*self.good())
        key, said = self.kept["APPLE_SIGNING_KEY"], len(World.said)
        self.assertEqual(self.run_(), 0, self.out + self.err)
        self.assertEqual((self.questions, len(World.said)), ([], said))
        self.assertEqual(self.run_(*self.good(), again=True), 0, self.out + self.err)
        self.assertEqual((self.kept["APPLE_SIGNING_KEY"], len(World.apps), len(World.policies), len(World.pins)), (key, 2, 2, 1))

    def test_what_is_typed_wrong_is_asked_again_with_the_reason(self):
        other = self.dir / "AuthKey_ZZZZZ99999.p8"
        other.write_text(fake.openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256").decode())
        note = self.dir / "note.txt"
        note.write_text("hello")
        good = self.good()
        self.assertEqual(self.run_("ABCDE12345", ISSUER, "/nowhere", str(note), str(other), *good[:2], "soon", "February 30, 2027", "26 Dec 2027", "wrong", good[3], "alex", good[4]), 0, self.out + self.err)
        for reason in ("not an Issuer ID", "no file at that place", "not the key Apple gave", "Apple refuses the key", "not a day like", "no such day", "refuses the token", "not an e-mail"):
            self.assertIn(reason, self.out)
        self.assertEqual((self.kept["APPLE_KEY"], self.kept["APPLE_MEMBERSHIP"]), (self.key, "2027-12-26"))

    def test_it_stops_where_somebody_else_has_to_do_something(self):
        self.admin = False
        self.assertEqual(self.run_(), 1)
        self.assertIn("sign in as them", self.err)
        self.admin, World.team = True, ""
        self.assertEqual(self.run_(*self.good()), 1)
        self.assertIn("one.dash.cloudflare.com", self.err)
        self.assertEqual(World.secrets, {})

    def test_an_application_that_was_there_is_used_and_left(self):
        host = self.page.removeprefix("http://")
        World.apps.append({"id": "theirs", "name": "Mine", "domain": f"{host}/apps", "aud": "its-aud"})
        self.assertEqual(self.run_(*self.good()), 0, self.out + self.err)
        self.assertEqual(World.apps[0], {"id": "theirs", "name": "Mine", "domain": f"{host}/apps", "aud": "its-aud"})
        self.assertEqual(World.secrets["ACCESS_AUD"], "its-aud")

    def test_days(self):
        for said, day in {"December 26, 2027": "2027-12-26", "Dec 6 2027": "2027-12-06", "6 December 2027": "2027-12-06", "2027-1-9": "2027-01-09"}.items():
            self.assertEqual(phones.renewal(said), day)
        self.assertEqual(date.fromisoformat(phones.renewal("May 1, 2027")).month, 5)

    def test_it_knows_whose_standards_it_is(self):
        self.assertRegex(phones.repository(), r"^[\w-]+/standards$")


if __name__ == "__main__":
    unittest.main()
