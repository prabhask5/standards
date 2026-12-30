"""reconcile.py against a fake GitHub: what it changes, and that a compliant repository is left alone."""

import base64
import os
import contextlib
import io
import json
import sys
import tomllib
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "reconcile"))
import reconcile  # noqa: E402

from standards_ci import standard  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent / "fakes"))
import somebodys  # noqa: E402

STD = standard.over(tomllib.loads((ROOT / "defaults.toml").read_text()), {
    "owner": "prabhask5",
    "audit": {"license_holder": "Claude Code", "checkable": {"only": {"A demo of every screen and state, on invented data": ["lantern", "harbor", "standards"]}}},
    "repos": {"papers": {"skip": ["ruleset", "secret_scanning", "files", "audit", "secrets"], "leave": ["allow_auto_merge"]},
              "standards": {"skip": ["files"], "audit_exempt": ["Dockerfile | install.sh | deploy | */Dockerfile | wrangler.jsonc | wrangler.toml"]},
              "almanac": {"audit_exempt": ["An API for everything its screens do, described (OpenAPI)", "Stand-ins for outside services, which can fail on request"]}}})


def setUpModule():
    for p in somebodys.settings({**STD, "owner": "prabhask5"}):
        p.start()
        unittest.addModuleCleanup(p.stop)


class FakeGitHub(reconcile.GitHub):
    def __init__(self, data: dict):
        super().__init__("token", apply=True)
        self.data, self.sent = data, []

    def pages(self, path):
        return self.get(path)

    def call(self, method, path, body=None, ok404=False):
        if method != "GET":
            self.sent.append((method, path, body))
            return {}
        key = path if path in self.data else path.split("?")[0]
        if key in self.data:
            v = self.data[key]
            if isinstance(v, Exception):
                raise v
            return v
        if ok404:
            return None
        raise reconcile.GitHubError(404, "Not Found")


def repo(**kw) -> dict:
    r = {"full_name": "prabhask5/x", "name": "x", "id": 7, "private": False, "default_branch": "main", "description": "What it is.",
         "owner": {"login": "prabhask5"}, **{k: v for k, v in STD["settings"].items()}}
    r.update(kw)
    return r


class People(unittest.TestCase):
    ME = {"login": "prabhask5", "permissions": {"admin": True, "push": True}}
    ALEX = {"login": "alex", "permissions": {"admin": False, "push": True}}
    READER = {"login": "sam", "permissions": {"pull": True, "push": False}}

    def look(self, people, invited=(), std=STD):
        gh = FakeGitHub({"/repos/prabhask5/x/collaborators": people, "/repos/prabhask5/x/invitations": list(invited)})
        reconcile.step_people(gh, repo(), std)
        return gh

    def test_the_owner_alone_can_write(self):
        gh = self.look([self.ME, self.READER])
        self.assertEqual((gh.sent, gh.said[0]["ok"]), ([], True))
        self.assertFalse(self.look([self.ME, self.ALEX], std={**STD, "people": {"may_write": ["alex"]}}).sent)

    def test_anybody_else_fails_the_run_and_is_named_only_where_the_owner_looks(self):
        invited = [{"invitee": {"login": "robin"}, "permissions": "write"}, {"invitee": {"login": "sam"}, "permissions": "read"}]
        gh = FakeGitHub({"/user/repos": [repo()], "/repos/prabhask5/x": repo(),
                         "/repos/prabhask5/x/collaborators": [self.ME, self.ALEX], "/repos/prabhask5/x/invitations": invited})
        with mock.patch.object(reconcile, "GitHub", lambda token, apply: gh), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(reconcile.main(["--apply", "--only", "people"]), 1)
        self.assertEqual(len(gh.said), 1)
        self.assertTrue(gh.said[0]["says"].startswith("alex, robin can too"), gh.said)
        self.assertIn("2 accounts besides the owner", out.getvalue())
        self.assertNotIn("alex", out.getvalue())
        self.assertEqual(gh.sent, [], "nobody's access is taken away")


class Settings(unittest.TestCase):
    def test_only_differences_are_sent(self):
        gh = FakeGitHub({})
        reconcile.step_settings(gh, repo(allow_merge_commit=True), STD)
        self.assertEqual(gh.sent, [("PATCH", "/repos/prabhask5/x", {"allow_merge_commit": False})])

    def test_left_settings_are_not_sent(self):
        std = {**STD, "repos": {"x": {"leave": ["allow_auto_merge"]}}}
        gh = FakeGitHub({})
        reconcile.step_settings(gh, repo(allow_auto_merge=False), std)
        self.assertEqual(gh.sent, [])

    def test_a_setting_github_keeps_is_named(self):
        class Keeps(FakeGitHub):
            def call(self, method, path, body=None, ok404=False):
                super().call(method, path, body, ok404)
                return {"allow_auto_merge": False}
        gh = Keeps({})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            reconcile.step_settings(gh, repo(allow_auto_merge=False), STD)
        self.assertIn("GitHub kept allow_auto_merge=False", out.getvalue())
        self.assertIn("leave = [...] under [repos.x]", out.getvalue())

    def test_one_with_an_exception_leaves_auto_merge(self):
        gh = FakeGitHub({})
        reconcile.step_settings(gh, repo(name="papers", private=True, allow_auto_merge=False), STD)
        self.assertEqual(gh.sent, [])

    def test_compliant_repository_is_untouched(self):
        gh = FakeGitHub({})
        reconcile.step_settings(gh, repo(), STD)
        self.assertEqual(gh.sent, [])


STUB = {"content": base64.b64encode((ROOT / "templates/ci.yml").read_bytes()).decode(), "sha": "s"}


class Ruleset(unittest.TestCase):
    def test_waits_while_other_ci_runs_the_repository(self):
        gh = FakeGitHub({"/repos/prabhask5/x/contents/.github/workflows": [{"name": "old-ci.yml"}],
                         "/repos/prabhask5/x/rulesets": []})
        reconcile.step_ruleset(gh, repo(), STD)
        self.assertEqual(gh.sent, [])

    OLD_CI = {"/repos/prabhask5/x/contents/.github/workflows": [{"name": "old-ci.yml"}],
              "/repos/prabhask5/x/contents/.github/workflows/ci.yml?ref=main": {
                  "content": base64.b64encode(b"jobs: {required: {}}").decode(), "sha": "o"},
              "/repos/prabhask5/x/contents/.github/workflows/ci.yml?ref=abc": STUB,
              "/repos/prabhask5/x/rulesets": [{"id": 7, "name": "main"}]}

    @staticmethod
    def pr(number, ref, repo_name="prabhask5/x", sha="abc"):
        return {"number": number, "head": {"ref": ref, "sha": sha, "repo": {"full_name": repo_name}}}

    def test_a_migration_pull_request_makes_it_ready(self):
        gh = FakeGitHub({**self.OLD_CI, "/repos/prabhask5/x/pulls": [self.pr(9, "standards")]})
        self.assertEqual(reconcile.pipeline_ready(gh, repo()), (True, "#9 brings the shared pipeline"))
        reconcile.step_ruleset(gh, repo(), STD)
        self.assertEqual([(m, p) for m, p, _ in gh.sent], [
            ("POST", "/repos/prabhask5/x/rulesets"), ("DELETE", "/repos/prabhask5/x/rulesets/7")])

    def test_the_reconcilers_own_stub_and_forks_do_not_count(self):
        prs = [self.pr(2, reconcile.BRANCH), self.pr(5, "standards", repo_name="someone/x")]
        gh = FakeGitHub({**self.OLD_CI, "/repos/prabhask5/x/pulls": prs})
        self.assertFalse(reconcile.pipeline_ready(gh, repo())[0])
        reconcile.step_ruleset(gh, repo(), STD)
        self.assertEqual(gh.sent, [])

    def test_a_pull_request_without_the_stub_does_not_count(self):
        gh = FakeGitHub({**self.OLD_CI, "/repos/prabhask5/x/pulls": [self.pr(4, "feature", sha="def")]})
        self.assertFalse(reconcile.pipeline_ready(gh, repo())[0])

    def test_applies_at_once_to_a_repository_without_ci(self):
        gh = FakeGitHub({"/repos/prabhask5/x/rulesets": []})
        reconcile.step_ruleset(gh, repo(), STD)
        self.assertEqual([(m, p) for m, p, _ in gh.sent], [("POST", "/repos/prabhask5/x/rulesets")])

    def test_creates_and_replaces_old_protection(self):
        gh = FakeGitHub({"/repos/prabhask5/x/contents/.github/workflows/ci.yml": STUB,
                         "/repos/prabhask5/x/rulesets": [{"id": 7, "name": "main"}],
                         "/repos/prabhask5/x/branches/main/protection": {"url": "…"}})
        reconcile.step_ruleset(gh, repo(), STD)
        self.assertEqual([(m, p) for m, p, _ in gh.sent], [
            ("POST", "/repos/prabhask5/x/rulesets"),
            ("DELETE", "/repos/prabhask5/x/rulesets/7"),
            ("DELETE", "/repos/prabhask5/x/branches/main/protection")])
        body = gh.sent[0][2]
        checks = next(r for r in body["rules"] if r["type"] == "required_status_checks")
        self.assertEqual(checks["parameters"]["required_status_checks"], [{"context": "ci / required", "integration_id": 15368}])
        self.assertEqual(body["bypass_actors"], [], "nobody, until the owner turns \"Merge anyway\" on")

    def test_existing_matching_ruleset_is_kept(self):
        want = reconcile.desired_ruleset(STD)
        gh = FakeGitHub({"/repos/prabhask5/x/contents/.github/workflows/ci.yml": STUB,
                         "/repos/prabhask5/x/rulesets": [{"id": 3, "name": want["name"]}],
                         "/repos/prabhask5/x/rulesets/3": {**want, "id": 3}})
        reconcile.step_ruleset(gh, repo(), STD)
        self.assertEqual(gh.sent, [])

    def test_private_on_free_plan_is_reported_not_failed(self):
        gh = FakeGitHub({"/repos/prabhask5/x/contents/.github/workflows/ci.yml": STUB,
                         "/repos/prabhask5/x/rulesets": reconcile.GitHubError(403, "Upgrade to GitHub Pro")})
        reconcile.step_ruleset(gh, repo(private=True), STD)
        self.assertEqual(gh.sent, [])


def lets(*apps):
    return [{"actor_id": a, "actor_type": "Integration", "bypass_mode": "pull_request"} for a in apps]


class MergeAnyway(unittest.TestCase):
    """The switch in the dashboard's Settings: a variable of the standards repository says which App, and whether."""
    SAID = f"/repos/{reconcile.STANDARDS_REPO}/actions/variables/{reconcile.ANYWAY}"

    def run_with(self, said, there=(), unreadable=None, installed=True):
        """What the rule of a repository lets through afterwards, and what the run said."""
        name = STD["ruleset"]["name"]
        data = {"/user/repos": [repo()], "/repos/prabhask5/x": repo(), "/repos/prabhask5/x/contents/.github/workflows/ci.yml": STUB,
                "/repos/prabhask5/x/rulesets": [{"id": 3, "name": name}],
                "/repos/prabhask5/x/rulesets/3": {**reconcile.desired_ruleset(STD), "bypass_actors": list(there), "id": 3}}
        if said is not None:
            data[self.SAID] = {"value": said if isinstance(said, str) else json.dumps(said)}
        if unreadable:
            data[self.SAID] = reconcile.GitHubError(unreadable, "no")

        class Strict(FakeGitHub):
            def call(self, method, path, body=None, ok404=False):
                if method == "PUT" and body.get("bypass_actors") and not installed:
                    raise reconcile.GitHubError(422, "Actor dash integration must be part of the ruleset source or owner organization")
                return super().call(method, path, body, ok404)

        gh = Strict(data)
        with mock.patch.object(reconcile, "GitHub", lambda token, apply: gh), contextlib.redirect_stdout(io.StringIO()) as out:
            code = reconcile.main(["--apply", "--only", "ruleset"])
        sent = [b for m, p, b in gh.sent if p.endswith("/rulesets/3")]
        note = next(x for x in gh.said if x["name"] == reconcile.NAMES["ruleset"])
        return (sent[0]["bypass_actors"] if sent else None), note, code, out.getvalue()

    ON, OFF = {"app": 77, "on": True}, {"app": 77, "on": False}

    def test_on_lets_the_app_through_and_says_so_where_the_dashboard_reads_it(self):
        sent, note, code, _ = self.run_with(self.ON)
        self.assertEqual((sent, note["ok"], note["apps"], code), (lets(77), True, [77], 0))
        self.assertEqual(self.run_with(self.ON, there=lets(77))[0], None, "it is so already")

    def test_off_and_another_app_take_the_old_one_out(self):
        sent, note, code, _ = self.run_with(self.OFF, there=lets(77))
        self.assertEqual((sent, note["apps"], code), ([], [], 0))
        self.assertEqual(self.run_with(self.ON, there=lets(12))[0], lets(77))

    def test_nothing_said_leaves_the_app_that_is_there(self):
        sent, note, code, _ = self.run_with(None, there=lets(12))
        self.assertEqual((sent, note["apps"], code), (None, [12], 0))

    def test_a_person_or_a_way_past_pull_requests_is_never_left(self):
        always = [{"actor_id": 12, "actor_type": "Integration", "bypass_mode": "always"}]
        admin = [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "pull_request"}]
        for there in (always, admin):
            self.assertEqual(self.run_with(None, there=there)[0], [], there)
        self.assertEqual(self.run_with(self.ON, there=[{**always[0], "actor_id": 77}])[0], lets(77))

    def test_where_the_app_is_not_installed_the_rule_holds_without_it(self):
        sent, note, code, out = self.run_with(self.ON, installed=False)
        self.assertEqual((sent, note["ok"], note["apps"], code), (None, True, [], 0))
        self.assertIn("installed here?", out)
        self.assertEqual(self.run_with(self.ON, there=lets(12), installed=False)[0], [], "the App of before goes")

    def test_what_cannot_be_read_changes_nothing_and_is_told(self):
        sent, note, code, _ = self.run_with(self.ON, there=lets(12), unreadable=500)
        self.assertEqual((sent, note["apps"], code), (None, [12], 1))
        for said in ("no JSON", "[1]", {"app": "77", "on": True}, {"app": 77, "on": "yes"}, {"app": 77}):
            sent, _, code, _ = self.run_with(said, there=lets(12))
            self.assertEqual((sent, code), (None, 1), said)


class Gate(unittest.TestCase):
    """Whose check the rule asks for: the dashboard's while it is there, else the job's own."""
    AT = f"/repos/{reconcile.STANDARDS_REPO}/actions/variables/{reconcile.GATE}"

    def ask(self, value='{"app": 42, "repos": ["prabhask5/x"]}', answers=(b"ok\n",), address="https://ci.example.com/"):
        gh, asked = FakeGitHub({self.AT: {"value": value}} if value else {}), []

        def answer(request, timeout):
            asked.append(request.full_url)
            said = answers[min(len(asked), len(answers)) - 1]
            if isinstance(said, Exception):
                raise said
            r = mock.MagicMock(status=200)
            r.__enter__.return_value.status, r.__enter__.return_value.read.return_value = 200, said
            return r
        with mock.patch.object(reconcile.urllib.request, "urlopen", answer):
            return reconcile.dashboard_gate(gh, address, sleep=lambda s: None), asked

    def test_only_a_dashboard_that_answers_counts(self):
        self.assertEqual(self.ask(), ((42, {"prabhask5/x"}), ["https://ci.example.com/hooks/gate"]))
        self.assertEqual(self.ask(answers=(OSError("down"), b"ok"))[0], (42, {"prabhask5/x"}), "it was being updated")
        self.assertIsNone(self.ask(answers=(OSError("down"),))[0])
        self.assertIsNone(self.ask(answers=(b"<!doctype html>",))[0], "a sign-in in front of it")
        for more in ({"value": ""}, {"address": ""}, {"value": '{"app": 42, "repos": []}'}):
            self.assertEqual(self.ask(**more), (None, []), more)
        with self.assertRaises(reconcile.Trouble):
            self.ask(value="[]")

    def rule(self, gate, refuses=False):
        class Refusing(FakeGitHub):
            def call(self, method, path, body=None, ok404=False):
                got = super().call(method, path, body, ok404)
                if refuses and method == "POST" and '"integration_id": 42' in json.dumps(body):
                    raise reconcile.GitHubError(422, "Integration is not installed")
                return got
        gh = Refusing({"/repos/prabhask5/x/contents/.github/workflows/ci.yml?ref=main": STUB, "/repos/prabhask5/x/rulesets": []})
        gh.gate = gate
        with contextlib.redirect_stdout(io.StringIO()):
            reconcile.step_ruleset(gh, repo(), STD)
        return [next(r for r in b["rules"] if r["type"] == "required_status_checks")["parameters"]["required_status_checks"] for m, p, b in gh.sent if p.endswith("/rulesets")]

    def test_the_rule(self):
        job, dash = [{"context": "ci / required", "integration_id": 15368}], [{"context": "standards / required", "integration_id": 42}]
        self.assertEqual(self.rule(None), [job])
        self.assertEqual(self.rule((42, {"prabhask5/x"})), [dash])
        self.assertEqual(self.rule((42, {"prabhask5/another"})), [job])
        self.assertEqual(self.rule((42, {"prabhask5/x"}), refuses=True), [dash, job], "the App is not installed there")

    def test_the_two_programs_name_the_check_alike(self):
        said = (ROOT / "dashboard/gate.go").read_text()
        for word in (STD["ruleset"]["dashboard_check"], reconcile.GATE):
            self.assertIn(f'"{word}"', said)


class Gone(unittest.TestCase):
    def main_of(self, answer):
        gh, out = FakeGitHub({"/repos/prabhask5/x": answer}), io.StringIO()
        with mock.patch.object(reconcile, "GitHub", lambda *_: gh), contextlib.redirect_stdout(out):
            return reconcile.main(["--apply", "--repo", "x", "--only", "settings"]), gh.sent, out.getvalue()

    def test_a_copy_of_the_framework_is_nobodys_to_hold(self):
        # The first one ever made got a pull request, a CI and a checklist of the repository it replaces.
        gh, out = FakeGitHub({"/repos/prabhask5/x": repo(), "/repos/prabhask5/x/contents/framework.json?ref=main": {"content": base64.b64encode(b"{}").decode(), "sha": "1"}}), io.StringIO()
        with mock.patch.object(reconcile, "GitHub", lambda *_: gh), contextlib.redirect_stdout(out):
            self.assertEqual(reconcile.main(["--apply", "--repo", "x"]), 0, out.getvalue())
        self.assertEqual(gh.sent, [], out.getvalue())
        self.assertIn("its owner's own", out.getvalue())

    def test_a_private_one_is_asked_for_by_its_number_and_named_in_no_log(self):
        gh, out = FakeGitHub({"/repositories/77": {**repo(), "id": 77, "private": True}}), io.StringIO()
        with mock.patch.object(reconcile, "GitHub", lambda *_: gh), contextlib.redirect_stdout(out), mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            reconcile.main(["--apply", "--repo", "id:77", "--only", "people"])
        said = out.getvalue()
        self.assertLess(said.index("::add-mask::prabhask5/x\n::add-mask::x\n"), said.index("prabhask5/x (private, id:77)"))

    def test_a_repository_deleted_since_the_run_was_asked_for_is_nothing_to_do(self):
        code, sent, said = self.main_of(reconcile.GitHubError(404, "Not Found"))
        self.assertEqual((code, sent), (0, []))
        self.assertIn("deleted", said)

    def test_any_other_answer_is_a_failure(self):
        with self.assertRaises(reconcile.GitHubError):
            self.main_of(reconcile.GitHubError(500, "Trouble"))


class Files(unittest.TestCase):
    STUB = base64.b64encode((ROOT / "templates/ci.yml").read_bytes()).decode()
    HOOK = base64.b64encode((ROOT / "templates/pre-push").read_bytes()).decode()

    def main_with(self, hook_mode="100755", prs=()):
        return {
            "/repos/prabhask5/x/contents/.github/workflows/ci.yml": {"content": self.STUB, "sha": "s"},
            "/repos/prabhask5/x/contents/.githooks/pre-push": {"content": self.HOOK, "sha": "h"},
            "/repos/prabhask5/x/git/trees/main": {"tree": [
                {"path": ".github/workflows/ci.yml", "mode": "100644", "type": "blob"},
                {"path": ".githooks/pre-push", "mode": hook_mode, "type": "blob"}]},
            "/repos/prabhask5/x/pulls": list(prs),
        }

    def test_the_hook_template_is_executable(self):
        self.assertTrue(os.access(ROOT / "templates/pre-push", os.X_OK))
        self.assertEqual(reconcile.mode_of("templates/pre-push"), "100755")
        self.assertEqual(reconcile.mode_of("templates/ci.yml"), "100644")

    def test_opens_a_pull_request_with_the_stub_and_the_hook(self):
        gh = FakeGitHub({"/repos/prabhask5/x/pulls": [],
                         "/repos/prabhask5/x/git/ref/heads/main": {"object": {"sha": "abc"}},
                         "/repos/prabhask5/x/git/commits/abc": {"tree": {"sha": "t0"}}})
        reconcile.step_files(gh, repo(), STD)
        self.assertEqual([(m, p) for m, p, _ in gh.sent], [
            ("POST", "/repos/prabhask5/x/git/trees"), ("POST", "/repos/prabhask5/x/git/commits"),
            ("POST", "/repos/prabhask5/x/git/refs"), ("POST", "/repos/prabhask5/x/pulls")])
        tree = gh.sent[0][2]
        self.assertEqual(tree["base_tree"], "t0")
        entries = {e["path"]: e for e in tree["tree"]}
        self.assertEqual(entries[".github/workflows/ci.yml"]["mode"], "100644")
        self.assertEqual(entries[".github/workflows/ci.yml"]["content"], (ROOT / "templates/ci.yml").read_text())
        self.assertEqual(entries[".githooks/pre-push"]["mode"], "100755")
        self.assertEqual(entries[".githooks/pre-push"]["content"], (ROOT / "templates/pre-push").read_text())
        self.assertEqual(gh.sent[1][2]["parents"], ["abc"])
        self.assertEqual(gh.sent[2][2]["ref"], "refs/heads/standard/files")
        self.assertEqual(gh.sent[3][2]["title"], "Use the shared pipeline")

    def test_up_to_date_files_do_nothing(self):
        gh = FakeGitHub(self.main_with())
        reconcile.step_files(gh, repo(), STD)
        self.assertEqual(gh.sent, [])

    def test_a_hook_that_is_not_executable_is_fixed(self):
        data = self.main_with(hook_mode="100644")
        data["/repos/prabhask5/x/git/ref/heads/main"] = {"object": {"sha": "abc"}}
        data["/repos/prabhask5/x/git/commits/abc"] = {"tree": {"sha": "t0"}}
        gh = FakeGitHub(data)
        reconcile.step_files(gh, repo(), STD)
        tree = gh.sent[0][2]["tree"]
        self.assertEqual([(e["path"], e["mode"]) for e in tree], [(".githooks/pre-push", "100755")])
        self.assertEqual(gh.sent[-1][2]["title"], "Keep the standard's files up to date")

    def test_an_open_pull_request_is_updated_not_duplicated(self):
        data = self.main_with()
        del data["/repos/prabhask5/x/contents/.githooks/pre-push"]  # the hook changed in the template
        data["/repos/prabhask5/x/pulls"] = [{"number": 9}]
        data["/repos/prabhask5/x/git/ref/heads/standard/files"] = {"object": {"sha": "b1"}}
        data["/repos/prabhask5/x/git/trees/standard/files"] = {"tree": []}
        data["/repos/prabhask5/x/git/commits/b1"] = {"tree": {"sha": "t1"}}
        gh = FakeGitHub(data)
        reconcile.step_files(gh, repo(), STD)
        self.assertEqual([(m, p) for m, p, _ in gh.sent], [
            ("POST", "/repos/prabhask5/x/git/trees"), ("POST", "/repos/prabhask5/x/git/commits"),
            ("PATCH", "/repos/prabhask5/x/git/refs/heads/standard/files")])

    def test_a_pull_request_that_conflicts_starts_again_from_the_default_branch(self):
        data = self.main_with(hook_mode="100644")
        data["/repos/prabhask5/x/pulls"] = [{"number": 9}]
        data["/repos/prabhask5/x/pulls/9"] = {"number": 9, "mergeable": False}
        data["/repos/prabhask5/x/git/ref/heads/standard/files"] = {"object": {"sha": "b1"}}
        data["/repos/prabhask5/x/git/ref/heads/main"] = {"object": {"sha": "abc"}}
        data["/repos/prabhask5/x/git/commits/abc"] = {"tree": {"sha": "t0"}}
        gh = FakeGitHub(data)
        reconcile.step_files(gh, repo(), STD)
        self.assertEqual(gh.sent[1][2]["parents"], ["abc"])
        self.assertEqual((gh.sent[2][1], gh.sent[2][2]["force"]), ("/repos/prabhask5/x/git/refs/heads/standard/files", True))
        self.assertEqual(len(gh.sent), 3)

    def test_a_branch_left_without_a_pull_request_starts_again_from_the_default_branch(self):
        data = self.main_with(hook_mode="100644")
        data["/repos/prabhask5/x/git/ref/heads/standard/files"] = {"object": {"sha": "old"}}
        data["/repos/prabhask5/x/git/ref/heads/main"] = {"object": {"sha": "abc"}}
        data["/repos/prabhask5/x/git/commits/abc"] = {"tree": {"sha": "t0"}}
        gh = FakeGitHub(data)
        reconcile.step_files(gh, repo(), STD)
        self.assertEqual(gh.sent[1][2]["parents"], ["abc"])
        self.assertTrue(gh.sent[2][2]["force"])
        self.assertEqual(gh.sent[3][1], "/repos/prabhask5/x/pulls")

    def test_moot_pull_request_is_closed(self):
        gh = FakeGitHub(self.main_with(prs=[{"number": 9}]))
        reconcile.step_files(gh, repo(), STD)
        self.assertEqual([(m, p) for m, p, _ in gh.sent], [
            ("PATCH", "/repos/prabhask5/x/pulls/9"), ("DELETE", "/repos/prabhask5/x/git/refs/heads/standard/files")])


class Start(unittest.TestCase):
    """A repository that was just made."""

    AT = "/repos/prabhask5/x/git"

    def files(self, gh, path):
        """What was committed: path → (mode, content)."""
        return {e["path"]: (e["mode"], e["content"]) for m, p, b in gh.sent if p == path for e in b["tree"]}

    def test_one_with_code_gets_the_files_on_its_default_branch(self):
        gh = FakeGitHub({f"{self.AT}/ref/heads/main": {"object": {"sha": "h1"}}, f"{self.AT}/commits/h1": {"tree": {"sha": "t1"}},
                         f"{self.AT}/trees/main": {"tree": [{"path": "src/main.rs", "mode": "100644", "type": "blob"}]}})
        reconcile.step_start(gh, repo(), STD)
        got = self.files(gh, f"{self.AT}/trees")
        self.assertEqual(got[".github/workflows/ci.yml"], ("100644", (ROOT / "templates/ci.yml").read_text()))
        self.assertEqual(got[".githooks/pre-push"][0], "100755")
        self.assertIn(f"Copyright (c) {reconcile.datetime.now().year} Claude Code", got["LICENSE"][1])
        self.assertEqual(gh.sent[0][2]["base_tree"], "t1", "what is there stays")
        self.assertEqual(gh.sent[-1][:2], ("PATCH", f"{self.AT}/refs/heads/main"))
        self.assertNotIn("force", gh.sent[-1][2])

    def test_an_empty_one_gets_its_first_commit(self):
        gh = FakeGitHub({f"{self.AT}/commits/first": {"tree": {"sha": "t0"}}})
        call = gh.call
        gh.call = lambda m, p, b=None, ok404=False: (call(m, p, b, ok404), {"commit": {"sha": "first"}})[1] if m == "PUT" else call(m, p, b, ok404)
        reconcile.step_start(gh, repo(), STD)
        self.assertEqual(gh.sent[0][:2], ("PUT", "/repos/prabhask5/x/contents/LICENSE"))
        self.assertEqual(sorted(self.files(gh, f"{self.AT}/trees")), [".githooks/pre-push", ".github/workflows/ci.yml"])
        self.assertEqual(gh.sent[2][2]["parents"], ["first"])

    def test_one_with_a_licence_keeps_it_and_one_with_workflows_is_left_to_the_pull_request(self):
        data = {f"{self.AT}/ref/heads/main": {"object": {"sha": "h1"}}, f"{self.AT}/commits/h1": {"tree": {"sha": "t1"}},
                f"{self.AT}/trees/main": {"tree": [{"path": "LICENSE.md", "mode": "100644", "type": "blob"}]}}
        gh = FakeGitHub(data)
        reconcile.step_start(gh, repo(), STD)
        self.assertNotIn("LICENSE", self.files(gh, f"{self.AT}/trees"))
        gh = FakeGitHub({**data, "/repos/prabhask5/x/contents/.github/workflows": [{"name": "old.yml"}]})
        reconcile.step_start(gh, repo(), STD)
        self.assertEqual(gh.sent, [])

    def test_a_push_in_between_and_a_branch_that_is_protected(self):
        class Moving(FakeGitHub):
            left = 1

            def call(self, method, path, body=None, ok404=False):
                if method == "PATCH" and self.left:
                    self.left -= 1
                    raise reconcile.GitHubError(422, "Update is not a fast forward")
                return super().call(method, path, body, ok404)
        data = {f"{self.AT}/ref/heads/main": {"object": {"sha": "h1"}}, f"{self.AT}/commits/h1": {"tree": {"sha": "t1"}}, f"{self.AT}/trees/main": {"tree": []}}
        gh = Moving(data)
        with mock.patch.object(reconcile.time, "sleep"):
            reconcile.step_start(gh, repo(), STD)
            self.assertEqual([m for m, _, _ in gh.sent].count("PATCH"), 1)
            gh = Moving(data)
            gh.left = 9
            reconcile.step_start(gh, repo(), STD)  # said, and left to the pull request
        self.assertNotIn("PATCH", [m for m, _, _ in gh.sent])


class OwnPullRequest(unittest.TestCase):
    """The reconciler's own pull request merges by itself, and only that."""

    def merges(self, changed=(".github/workflows/ci.yml",), name="ci / required", conclusion="success", **pull):
        gh = FakeGitHub({"/repos/prabhask5/x/pulls/4": {"head": {"sha": "h"}, "mergeable": True, **pull}, "/repos/prabhask5/x/pulls/4/files": [{"filename": f} for f in changed],
                         "/repos/prabhask5/x/actions/runs": {"workflow_runs": [{"id": 9}]}, "/repos/prabhask5/x/actions/runs/9/jobs": {"jobs": [{"name": name, "conclusion": conclusion}]}})
        did = reconcile.merge_ours(gh, repo(), STD, 4, set(STD["files"].values()))
        self.assertEqual(did, [m for m, p, _ in gh.sent if p.endswith("/pulls/4/merge")] == ["PUT"])
        return did

    def test_it_merges_once_the_gate_passed_and_holds_only_the_standards_files(self):
        self.assertTrue(self.merges())
        self.assertFalse(self.merges(conclusion="failure"))
        self.assertFalse(self.merges(conclusion=None))
        self.assertFalse(self.merges(name="ci / one suite"))
        self.assertFalse(self.merges(changed=(".github/workflows/ci.yml", "src/main.rs")))
        self.assertFalse(self.merges(mergeable=False))


class Checklist(unittest.TestCase):
    def test_what_is_there_and_what_is_not_is_kept_for_the_dashboard(self):
        gh = FakeGitHub({"/repos/prabhask5/x/git/trees/main": {"tree": [{"path": "README.md"}]}, "/repos/prabhask5/x/issues": []})
        reconcile.step_audit(gh, repo(), STD)
        gh.note(reconcile.NAMES["files"], False, "ci.yml: pull request #4 brings it")
        reconcile.keep_checklist(gh, repo())
        method, path, body = gh.sent[-1]
        self.assertEqual((method, path), ("POST", "/repos/prabhask5/x/actions/variables"))
        said = {x["name"]: (x["ok"], x["says"]) for x in json.loads(body["value"])}
        self.assertEqual((said["README.md"], said["ARCHITECTURE.md"]), ((True, ""), (False, "missing")))
        self.assertEqual(said[reconcile.NAMES["files"]], (False, "ci.yml: pull request #4 brings it"))
        self.assertEqual(gh.changes, 1)  # the audit's issue; the note is none

    def test_the_same_is_not_written_again(self):
        gh = FakeGitHub({"/repos/prabhask5/x/actions/variables/STANDARD_CHECKLIST": {"value": '[{"name":"a","ok":true,"says":""}]'}})
        gh.note("a", True)
        reconcile.keep_checklist(gh, repo())
        self.assertEqual(gh.sent, [])


class Leftovers(unittest.TestCase):
    def test_a_runs_branch_goes_after_a_day(self):
        at = "/repos/prabhask5/x/git/commits/"
        gh = FakeGitHub({"/repos/prabhask5/x/git/matching-refs/heads/standards/run-": [
            {"ref": "refs/heads/standards/run-old", "object": {"sha": "a"}}, {"ref": "refs/heads/standards/run-new", "object": {"sha": "b"}}],
            "/repos/prabhask5/x/branches": [], at + "a": {"committer": {"date": "2026-12-20T00:00:00Z"}}, at + "b": {"committer": {"date": "2026-12-21T12:00:00Z"}}})
        reconcile.step_leftovers(gh, repo(), STD, now=1797897600)  # 2026-12-22T00:00Z
        self.assertEqual([p for _, p, _ in gh.sent], ["/repos/prabhask5/x/git/refs/heads/standards/run-old"])

    def test_the_pictures_of_a_pull_request_go_two_weeks_after_it_ended(self):
        ref = "refs/heads/standards/pictures-"
        gh = FakeGitHub({"/repos/prabhask5/x/git/matching-refs/heads/standards/pictures-": [{"ref": f"{ref}{n}"} for n in (1, 2, 3, 4, "mine")],
                         "/repos/prabhask5/x/branches": [], "/repos/prabhask5/x/pulls/1": {"closed_at": "2026-12-07T00:00:00Z"}, "/repos/prabhask5/x/pulls/2": {"closed_at": "2026-12-09T00:00:00Z"},
                         "/repos/prabhask5/x/pulls/3": {"closed_at": None}})  # 4 was never a pull request
        reconcile.step_leftovers(gh, repo(), STD, now=1797897600)  # 2026-12-22T00:00Z
        self.assertEqual([p.rpartition("-")[2] for _, p, _ in gh.sent], ["1", "4"])

    NOW = 1797897600  # 2026-12-22T00:00Z
    AT = "/repos/prabhask5/x"

    def goes(self, branches, closed=(), open_=(), pushed=None, std=STD, **more):
        """Which of these branches go. `closed` and `open_`: (branch, its last commit, when it ended or what it goes into)."""
        def pull(n, head, sha, **kw):
            return {"number": n, "head": {"ref": head, "sha": sha}, "base": {"ref": "main"}, **kw}
        gh = FakeGitHub({f"{self.AT}/branches": [{"name": "main", "commit": {"sha": "m"}}] + [{"name": b, "commit": {"sha": f"sha-{b}"}, **more} for b in branches],
                         f"{self.AT}/pulls?state=open": [pull(9, h, "x", base={"ref": b}) for h, b in open_],
                         **{f"{self.AT}/pulls?state=closed&head=prabhask5%3A{b.replace('/', '%2F')}": [pull(7, b, sha, closed_at=at)] for b, sha, at in closed},
                         **{f"{self.AT}/pulls?state=closed&head=prabhask5%3A{b.replace('/', '%2F')}": [] for b in branches if b not in [c[0] for c in closed]},
                         **{f"{self.AT}/activity?ref=refs%2Fheads%2F{b.replace('/', '%2F')}&per_page=1": [{"timestamp": at}] for b, at in (pushed or {}).items()}})
        reconcile.step_leftovers(gh, repo(), std, now=self.NOW)
        self.assertEqual({m for m, _, _ in gh.sent} - {"DELETE"}, set())
        return [p.removeprefix(f"{self.AT}/git/refs/heads/") for _, p, _ in gh.sent]

    def test_a_branch_goes_a_day_after_its_pull_request_ended(self):
        old, new = "2026-12-20T00:00:00Z", "2026-12-21T12:00:00Z"
        self.assertEqual(self.goes(["claude/old", "new"], closed=[("claude/old", "sha-claude/old", old), ("new", "sha-new", new)]), ["claude/old"])

    def test_what_was_pushed_after_the_pull_request_ended_waits_two_weeks(self):
        ended = [("more", "sha-before", "2026-12-01T00:00:00Z")]
        self.assertEqual(self.goes(["more"], closed=ended, pushed={"more": "2026-12-10T00:00:00Z"}), [])
        self.assertEqual(self.goes(["more"], closed=ended, pushed={"more": "2026-12-07T00:00:00Z"}), ["more"])

    def test_a_branch_without_a_pull_request_goes_two_weeks_after_its_last_push(self):
        self.assertEqual(self.goes(["tried", "at-work"], pushed={"tried": "2026-12-01T00:00:00Z", "at-work": "2026-12-20T00:00:00Z"}), ["tried"])

    def test_one_nobody_can_say_the_age_of_stays(self):
        self.assertEqual(self.goes(["odd"]), [])

    def test_an_open_pull_request_keeps_both_its_branches(self):
        old = "2026-11-01T00:00:00Z"
        self.assertEqual(self.goes(["top", "under"], open_=[("top", "under")], closed=[("top", "sha-top", old)], pushed={"under": old}), [])

    def test_protected_ones_and_those_to_keep_stay(self):
        old = {"gh-pages": "2026-11-01T00:00:00Z", "release/2": "2026-11-01T00:00:00Z", "context": "2026-11-01T00:00:00Z"}
        self.assertEqual(self.goes(list(old), pushed=old), ["context"])
        self.assertEqual(self.goes(list(old), pushed=old, std={**STD, "branches": {"keep": ["context", "gh-pages", "release/*"]}}), [])
        self.assertEqual(self.goes(["context"], pushed=old, protected=True), [])


class Night(unittest.TestCase):
    CI = {"/repos/prabhask5/x/contents/.github/workflows/ci.yml": {"content": base64.b64encode((ROOT / "templates/ci.yml").read_bytes()).decode(), "sha": "s"}}
    RUNS = "/repos/prabhask5/x/actions/workflows/ci.yml/runs"

    def look(self, *runs, ci=None):
        gh = FakeGitHub({**(self.CI if ci is None else ci), self.RUNS: {"workflow_runs": [{"event": e, "display_title": t, "name": "CI", "status": (s or ["completed"])[0]} for e, t, *s in runs]}, "/repos/prabhask5/x/issues": []})
        reconcile.step_night(gh, repo(), now=1797897600)
        return gh.sent

    def test_one_that_was_started_is_enough(self):
        self.assertEqual(self.look(("push", "Nightly"), ("workflow_dispatch", "Nightly")), [])
        self.assertEqual(self.look(("schedule", "CI")), [])

    def test_one_that_waits_for_github_to_begin_it_is_not_joined_by_another(self):
        self.assertEqual(self.look(("workflow_dispatch", "CI", "queued")), [])
        self.assertEqual(len(self.look(("workflow_dispatch", "CI"))), 1)

    def test_a_repository_without_a_night_gets_it(self):
        self.assertEqual(self.look(("push", "Nightly"), ("workflow_dispatch", "One suite, unit")),
                         [("POST", "/repos/prabhask5/x/actions/workflows/ci.yml/dispatches", {"ref": "main", "inputs": {"mode": "nightly"}})])

    def test_one_that_does_not_call_the_pipeline_has_none(self):
        self.assertEqual(self.look(ci={}), [])

    LEFT = {"run": "5", "commit": "c", "standards": "old", "ended": "2026-12-21T02:00:00Z", "left": {"unit": {}, "restore@fedora": {}}, "fixed": {}, "gone": []}

    def again(self, *checks, state=None, tag="new", by="Bot", moved="2026-12-21T03:00:00Z", refuses=False):
        """What is started where a night failed: `checks` are (status, conclusion, begun, ended)."""
        state = {**self.LEFT, **(state or {})}
        runs = [{"event": "workflow_dispatch", "display_title": "Nightly fix: unit", "status": s, "conclusion": c, "created_at": a, "updated_at": b} for s, c, a, b in checks]
        runs.append({"event": "workflow_dispatch", "display_title": "Nightly", "status": "completed", "conclusion": "failure", "created_at": "2026-12-21T00:00:00Z", "updated_at": "2026-12-21T02:00:00Z"})
        gh = FakeGitHub({**self.CI, self.RUNS: {"workflow_runs": runs}, f"/repos/{reconcile.STANDARDS_REPO}/commits/v2": {"sha": tag, "commit": {"committer": {"date": moved}}},
                         "/repos/prabhask5/x/issues": [{"body": reconcile.night.MARK + reconcile.night.note(state), "user": {"type": by}, "number": 3}]})
        if refuses:
            gh.write = mock.Mock(side_effect=reconcile.GitHubError(422, "Unexpected inputs provided"))
        with contextlib.redirect_stdout(io.StringIO()):
            reconcile.step_night(gh, repo(), now=1797897600)
        return [b["inputs"] for _, _, b in gh.sent]

    def test_a_failed_night_is_checked_again_with_a_newer_standards(self):
        all_ = [{"suite": "unit, restore@fedora", "night": "5"}]
        self.assertEqual(self.again(), all_)
        self.assertEqual(self.again(tag="old"), [])
        self.assertEqual(self.again(by="User"), [], "a stranger's")
        self.assertEqual(self.again(state={"left": {}}), [])
        self.assertEqual(self.again(("in_progress", None, "2026-12-21T04:00:00Z", "x")), [])
        self.assertEqual(self.again(("completed", "cancelled", "2026-12-21T04:00:00Z", "2026-12-21T04:10:00Z")), [], "somebody stopped it")
        self.assertEqual(self.again(("completed", "cancelled", "2026-12-21T02:30:00Z", "2026-12-21T02:40:00Z")), all_, "that was the version before")
        self.assertEqual(self.again(refuses=True), [], "a ci.yml from before is no failure")

    def test_a_check_that_could_not_be_finished_is_tried_again(self):
        def at(ended, **state):
            return len(self.again(("completed", "failure", "2026-12-21T04:00:00Z", ended), tag="old", state={"held": "9", **state}))
        self.assertEqual((at("2026-12-21T04:30:00Z"), at("2026-12-21T04:30:00Z", held=""), at("2026-12-22T11:50:00Z")), (1, 0, 0))

    def test_github_starts_no_second_one_by_its_own_clock(self):
        for file in ("templates/ci.yml", ".github/workflows/ci.yml"):
            self.assertNotIn("schedule", (ROOT / file).read_text(), file)


class Audit(unittest.TestCase):
    def tree(self, *paths):
        return {"tree": [{"path": p} for p in paths]}

    def test_lists_what_is_missing_and_a_wrong_license(self):
        # A holder other than standard.toml's is wrong, even the previous one.
        lic = base64.b64encode(b"MIT License\n\nCopyright (c) 2026 Prabhas Kurapati\n").decode()
        gh = FakeGitHub({"/repos/prabhask5/x/git/trees/main": self.tree("README.md", "LICENSE", "Dockerfile"),
                         "/repos/prabhask5/x/contents/LICENSE": {"content": lic, "sha": "l"},
                         "/repos/prabhask5/x/issues": []})
        reconcile.step_audit(gh, repo(), STD)
        (method, _, body), = gh.sent
        self.assertEqual(method, "POST")
        self.assertIn("- [ ] CLAUDE.md", body["body"])
        self.assertIn("copyright Claude Code", body["body"])
        self.assertNotIn("Dockerfile", body["body"])

    def test_closes_the_issue_when_complete(self):
        lic = base64.b64encode(b"MIT License\n\nCopyright (c) 2026 Claude Code\n").decode()
        paths = ["README.md", "LICENSE", "CLAUDE.md", "ARCHITECTURE.md", "tests/ci.toml", "docs/development.md", ".githooks/pre-push", "install.sh"]
        gh = FakeGitHub({"/repos/prabhask5/x/git/trees/main": self.tree(*paths),
                         "/repos/prabhask5/x/contents/LICENSE": {"content": lic, "sha": "l"},
                         "/repos/prabhask5/x/issues": [{"number": 5, "title": "Repository standards", "body": "…"}]})
        reconcile.step_audit(gh, repo(), STD)
        self.assertEqual(gh.sent[0][:2], ("PATCH", "/repos/prabhask5/x/issues/5"))

    def lacks(self, name, *paths):
        """What the issue of a repository that has everything else says an agent cannot check by itself."""
        lic = base64.b64encode(b"MIT License\n\nCopyright (c) 2026 Claude Code\n").decode()
        full = ["README.md", "LICENSE", "CLAUDE.md", "ARCHITECTURE.md", "docs/development.md", ".githooks/pre-push", "Dockerfile"]
        gh = FakeGitHub({f"/repos/prabhask5/{name}/git/trees/main": self.tree(*full, *paths),
                         f"/repos/prabhask5/{name}/contents/LICENSE": {"content": lic, "sha": "l"}, f"/repos/prabhask5/{name}/issues": []})
        reconcile.step_audit(gh, repo(full_name=f"prabhask5/{name}", name=name), STD)
        said = [line.removeprefix("- [ ] ").split()[0:2] for _, _, body in gh.sent for line in body["body"].splitlines() if line.startswith("- [ ]")]
        self.assertEqual([n["name"].split()[0:2] for n in gh.said if not n["ok"]], said)
        return [" ".join(x) for x in said]

    def test_names_what_keeps_an_agent_from_checking_a_repository_with_screens(self):
        self.assertEqual(self.lacks("lantern", "web/app.tsx"), ["An API", "A demo", "Stand-ins for"])
        self.assertEqual(self.lacks("lantern", "web/app.tsx", "db/migrations/0001_core.sql"), ["An API", "A demo", "Invented data", "Stand-ins for"])
        self.assertEqual(self.lacks("lantern", "web/app.tsx", "api/openapi.json", "web/demo/world.ts", "tests/fakes/mail.ts"), [])

    def test_asks_nothing_about_screens_of_a_repository_without_any(self):
        self.assertEqual(self.lacks("x", "src/main.rs", "tests/fixtures/page.tsx", "dev/compose.yml", "db/a.sql"), [])

    def test_a_demo_is_asked_only_of_the_repositories_that_are_to_have_one(self):
        self.assertEqual(self.lacks("x", "web/app.tsx"), ["An API", "Stand-ins for"])

    def test_leaves_out_what_a_repository_has_no_use_for(self):
        self.assertEqual(self.lacks("almanac", "src/routes/page.svelte"), [])


class Listing(unittest.TestCase):
    def test_a_compliant_repository_from_the_list_changes_nothing(self):
        # /user/repos gives abbreviated objects (no merge settings); the full object is compliant.
        abbreviated = {k: v for k, v in repo().items() if not k.startswith(("allow_", "squash_", "delete_", "pull_request_"))}
        fake = FakeGitHub({"/user/repos": [abbreviated], "/repos/prabhask5/x": repo()})
        original = reconcile.GitHub
        reconcile.GitHub = lambda token, apply: fake
        try:
            reconcile.main(["--apply", "--only", "settings"])
        finally:
            reconcile.GitHub = original
        self.assertEqual(fake.sent, [])


if __name__ == "__main__":
    unittest.main()
