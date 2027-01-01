"""`standards iphone setup`, from nothing to keys that sign: with stand-ins for Apple and GitHub, and somebody who types some of it wrong."""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "ci"), str(ROOT / "tests/fakes/iphone"), str(ROOT / "tests/fakes/github")]
import appstore as fake  # noqa: E402
from sealed import opens  # noqa: E402

from standards_ci import github, phones, standard  # noqa: E402

ISSUER = "57246542-96fe-1a63-e053-0824d011072a"


class Setup(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.key = fake.openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256").decode()
        self.apple = fake.AppStore(self.key)
        self.addCleanup(shutil.rmtree, self.apple.dir, True)
        at = fake.serve(self.apple)
        self.addCleanup(at.server_close)
        self.addCleanup(at.shutdown)
        self.file = self.dir / "a folder" / "AuthKey_ABCDE12345.p8"
        self.file.parent.mkdir()
        self.file.write_text(self.key)
        self.box = opens()
        self.kept, self.asked, self.admin, self.sent = {}, [], True, []
        for p in (mock.patch.object(github, "get", self.get), mock.patch.object(github, "call", self.call),
                  mock.patch.object(phones, "ask", self.ask),
                  mock.patch.dict(os.environ, {"STANDARDS_APPLE": f"http://127.0.0.1:{at.server_address[1]}", "STANDARDS_DASHBOARD": "https://ci.example.com"})):
            p.start()
            self.addCleanup(p.stop)

    def get(self, path, **_):
        if path.endswith("/secrets/public-key"):
            return {"key": self.box[0], "key_id": "1"}
        if path.endswith("/secrets"):
            return {"secrets": [{"name": n} for n in self.kept]}
        if path.endswith("deployment-branch-policies"):
            return {"branch_policies": [{"name": b["name"]} for m, p, b in self.sent if p.endswith("deployment-branch-policies")]}
        if "/actions/variables/" in path:
            if (name := path.rpartition("/")[2]) not in self.kept:
                raise github.Error(404, "Not Found")
            return {"value": self.kept[name]}
        if path == "user":
            return {"email": None}
        return {"permissions": {"admin": self.admin}, "default_branch": "main"}

    def call(self, method, path, body=None):
        if method == "DELETE":
            if self.kept.pop(path.rpartition("/")[2], None) is None:
                raise github.Error(404, "Not Found")
        elif "/secrets/" in path:
            self.kept[path.rpartition("/")[2]] = self.box[1](body["encrypted_value"])
            self.asked.append(path)
        elif "/actions/variables" in path:
            if method == "PATCH" and body["name"] not in self.kept:
                raise github.Error(404, "Not Found")
            self.kept[body["name"]] = body["value"]
        else:
            self.sent.append((method, path, body))
        return {}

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

    GOOD = [ISSUER, None, "December 26, 2027", ""]  # (the last: without notifications)

    def good(self):
        return [str(self.file).replace(" ", "\\ ") if a is None else a for a in self.GOOD]

    def test_from_nothing_to_keys_that_sign(self):
        self.assertEqual(self.run_(*self.good()), 0, self.out + self.err)
        self.assertEqual(self.answers, [])
        self.assertEqual({k: v for k, v in self.kept.items() if k != "APPLE_SIGNING_KEY"}, {"APPLE_ISSUER": ISSUER, "APPLE_KEY_ID": "ABCDE12345", "APPLE_KEY": self.key, "APPLE_MEMBERSHIP": "2027-12-26", "APPLE_PUSH_KEY_ID": "none"})
        self.assertIn("BEGIN PRIVATE KEY", self.kept["APPLE_SIGNING_KEY"])
        self.assertTrue(all("/environments/iphone/secrets/" in a for a in self.asked))
        self.assertEqual([(m, p.rpartition("/")[2]) for m, p, _ in self.sent], [("PUT", "iphone"), ("POST", "deployment-branch-policies"), ("POST", "dispatches")])
        self.assertIn("https://ci.example.com/apps", self.out)
        for secret in (self.key, self.kept["APPLE_SIGNING_KEY"]):
            self.assertNotIn(secret, self.out + self.err + json.dumps([a for a in self.asked]))

    def test_the_second_time_nothing_is_asked(self):
        self.run_(*self.good())
        key = self.kept["APPLE_SIGNING_KEY"]
        self.assertEqual(self.run_(), 0, self.out + self.err)
        self.assertEqual(self.questions, [])
        self.assertEqual(self.run_(*self.good(), again=True), 0, self.out + self.err)
        self.assertEqual(self.kept["APPLE_SIGNING_KEY"], key)

    def test_what_is_typed_wrong_is_asked_again_with_the_reason(self):
        other = self.dir / "AuthKey_ZZZZZ99999.p8"
        other.write_text(fake.openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256").decode())
        note = self.dir / "note.txt"
        note.write_text("hello")
        good = self.good()
        self.assertEqual(self.run_("ABCDE12345", ISSUER, "/nowhere", str(note), str(other), *good[:2], "soon", "February 30, 2027", "26 Dec 2027", ""), 0, self.out + self.err)
        for reason in ("not an Issuer ID", "no file at that place", "not the key Apple gave", "Apple refuses the key", "not a day like", "no such day"):
            self.assertIn(reason, self.out)
        self.assertEqual((self.kept["APPLE_KEY"], self.kept["APPLE_MEMBERSHIP"]), (self.key, "2027-12-26"))

    def test_the_key_for_notifications_is_optional_and_can_be_taken_back(self):
        self.assertEqual(self.run_(*self.good()), 0)
        self.assertIn("rings your iPhone apps for", " ".join(self.out.split()))
        file = self.dir / "AuthKey_PUSH123456.p8"
        file.write_text(self.key)
        other = self.dir / "AuthKey_RSA1234567.p8"
        other.write_text(fake.openssl("genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048").decode())
        named = self.dir / "key.p8"
        named.write_text(self.key)
        self.assertEqual(self.run_(*self.good()[:3], str(other), str(file), "my team", "TEAM123456", again=True), 0, self.out + self.err)
        self.assertEqual([self.kept[k] for k in ("APPLE_PUSH_KEY", "APPLE_PUSH_KEY_ID", "APPLE_TEAM_ID")], [self.key, "PUSH123456", "TEAM123456"])
        self.assertIn("holds no key of Apple's", self.out)
        self.assertIn("ten capital letters", self.out)
        self.assertNotIn(self.key, self.out + self.err)
        self.assertTrue(any(a.endswith("/environments/iphone/secrets/APPLE_PUSH_KEY") for a in self.asked))
        self.assertEqual(self.run_(), 0)
        self.assertEqual(self.questions, [])
        self.assertEqual(self.run_(*self.good()[:3], str(named), "ABCDEFGHIJ", "TEAM123456", again=True), 0)
        self.assertEqual(self.kept["APPLE_PUSH_KEY_ID"], "ABCDEFGHIJ")
        self.assertEqual(self.run_(*self.good(), again=True), 0)
        self.assertIn("Enter takes the key away", self.questions[-1][0])
        self.assertEqual((self.kept.get("APPLE_PUSH_KEY"), self.kept["APPLE_PUSH_KEY_ID"]), (None, "none"))

    def test_it_stops_where_somebody_else_has_to_do_something(self):
        self.admin = False
        self.assertEqual(self.run_(), 1)
        self.assertIn("sign in as them", self.err)
        self.admin = True
        with mock.patch.dict(os.environ, {"STANDARDS_DASHBOARD": ""}), mock.patch.object(phones.agents, "dashboard", lambda: ""):
            self.assertEqual(self.run_(), 1)
        self.assertIn("standards setup dashboard", self.err)

    def test_days(self):
        for said, day in {"December 26, 2027": "2027-12-26", "Dec 6 2027": "2027-12-06", "6 December 2027": "2027-12-06", "2027-1-9": "2027-01-09"}.items():
            self.assertEqual(phones.renewal(said), day)
        self.assertEqual(date.fromisoformat(phones.renewal("May 1, 2027")).month, 5)

    def test_it_knows_whose_standards_it_is(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / ".git").mkdir()
            (Path(d) / ".github/workflows").mkdir(parents=True)
            (Path(d) / ".github/workflows/ci.yml").write_text("    uses: alex/my-standards/.github/workflows/standards.yml@v2\n")
            self.assertEqual(standard.repository(d), "alex/my-standards")


if __name__ == "__main__":
    unittest.main()
