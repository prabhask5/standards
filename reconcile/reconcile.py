#!/usr/bin/env python3
"""Hold every repository of the owner to standard.toml: settings, ruleset, secrets, files, audit.

    reconcile.py [--apply] [--repo NAME ...] [--only settings,security,ruleset,secrets,files,audit]

Without --apply it only prints what it would change. Every step is idempotent: a repository that
already meets the standard is not touched. Needs GITHUB_TOKEN with administration, contents,
pull requests, workflows, secrets, variables and issues (read and write) on all repositories.
Secret values to copy come from the environment (the names in [secrets] copy).
"""

from __future__ import annotations

import argparse
import base64
import fnmatch
import functools
import hashlib
import json
import os
import re
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ci"))
from standards_ci import app, github, night, setup, standard  # noqa: E402  (what a failed night's issue says is read as a run reads it)
from standards_ci import seal as sealed  # noqa: E402

# This repository (owner/name): where the pipeline and the standard live. In Actions it is the
# repository running the reconciler, so a fork needs no edit here.
STANDARDS_REPO = os.environ.get("STANDARDS_REPO") or os.environ.get("GITHUB_REPOSITORY") or "prabhask5/standards"
API = os.environ.get("GITHUB_API_URL", "https://api.github.com")
STEPS = ("settings", "people", "security", "start", "ruleset", "secrets", "files", "leftovers", "night", "audit")
NIGHT_S = 30 * 3600  # without a night for so long, one is started: a day, and what a late one may be late
ENDED_S = 24 * 3600  # a branch whose work is over stays this long
IDLE_S = 14 * ENDED_S  # and one nobody says that of, this long after its last push
ISSUE_TITLE = "Repository standards"
BRANCH = "standard/files"
CHECKLIST = "STANDARD_CHECKLIST"
GATE = "STANDARDS_GATE"  # the dashboard's App and the repositories it says the gate in, in a variable of STANDARDS_REPO
ANYWAY = "STANDARDS_MERGE_ANYWAY"  # what the dashboard's Settings say of "Merge anyway", in a variable of STANDARDS_REPO
NAMES = {"settings": "How pull requests are merged", "people": "Who can open, close and merge", "security": "Alerts and secret scanning", "ruleset": "What the default branch takes",
         "secrets": "The secrets every repository has", "files": "The files every repository has"}


class GitHubError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status


class Trouble(Exception):
    """What the reconciler finds and leaves to the owner: it fails the run, so that it is seen."""


class GitHub:
    def __init__(self, token: str, apply: bool):
        self.token, self.apply, self.changes = token, apply, 0
        self.app = False  # it speaks as the owner's App, which sees the repositories it is installed on
        self.gate: tuple[int, set[str], bool] | None = None  # whose check the rules ask for (dashboard_gate); None: the job's
        self.anyway: list[int] | None = None  # the Apps "Merge anyway" lets through (merge_anyway); None: as it is
        self.held = lambda: []  # every repository that is held to the standard, asked for only where one moves
        self.said: list[dict] = []  # what of the repository at hand is as the standard has it, and what is not

    def note(self, name: str, ok: bool, says: str = "", **more) -> None:
        self.said.append({"name": name, "ok": ok, "says": says, **more})

    def call(self, method: str, path: str, body=None, ok404: bool = False):
        url = path if path.startswith("http") else API + path
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "repository-standards"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            if ok404 and (e.code == 404 or method == "GET" and e.code == 409):  # (409: a repository without a commit)
                return None
            try:
                msg = json.loads(e.read()).get("message", "")
            except ValueError:
                msg = e.reason
            raise GitHubError(e.code, msg) from None

    def get(self, path, **kw):
        return self.call("GET", path, **kw)

    def pages(self, path):
        sep = "&" if "?" in path else "?"
        out, page = [], 1
        while True:
            batch = self.get(f"{path}{sep}per_page=100&page={page}")
            out += batch
            if len(batch) < 100:
                return out
            page += 1

    def pages_of(self, path, key):
        """The same of an answer that has its list under a name."""
        out, page = [], 1
        while True:
            batch = (self.get(f"{path}&per_page=100&page={page}", ok404=True) or {}).get(key, [])
            out += batch
            if len(batch) < 100:
                return out
            page += 1

    def write(self, method: str, path: str, body=None, what: str = ""):
        """A change: printed always, sent only with --apply."""
        self.changes += 1
        print(f"    {'→' if self.apply else '(dry run)'} {what or method + ' ' + path}")
        if self.apply:
            return self.call(method, path, body)
        return {}


# ---------------------------------------------------------------------------------------------

def step_settings(gh: GitHub, repo: dict, std: dict) -> None:
    want = dict(std["settings"])
    if repo["private"]:
        want.pop("pull_request_creation_policy", None)  # already collaborators-only by nature
    own = std.get("repos", {}).get(repo["name"], {})
    for key in own.get("leave", []):
        want.pop(key, None)  # a setting GitHub doesn't offer this repository (see standard.toml)
    diff = {k: v for k, v in want.items() if repo.get(k) != v}
    if not diff:
        return
    got = gh.write("PATCH", f"/repos/{repo['full_name']}", diff,
                   "settings: " + ", ".join(f"{k}={v}" for k, v in diff.items()))
    # GitHub answers 200 and quietly keeps a setting the plan doesn't offer (auto-merge on a private
    # repository on the free plan). Say so, or the run would re-send it every hour without end.
    for k in [k for k in diff if got and k in got and got[k] != diff[k]]:
        if k == "allow_auto_merge" and repo["private"]:
            continue  # the one a private repository lacks on the Free plan, which does not say so anywhere
        print(f"    ! settings: GitHub kept {k}={got[k]} (not offered here); "
              f'add it to leave = [...] under [repos.{repo["name"]}] in standard.toml')


def step_people(gh: GitHub, repo: dict, std: dict) -> None:
    """Whoever can write can open, close and merge pull requests: the owner, whose agents and Apps act for
    him, and nobody else but who standard.toml names. Somebody's access is never taken away here: the owner
    gave it, and may have meant to."""
    name, meant = repo["full_name"], {repo["owner"]["login"], *std.get("people", {}).get("may_write", [])}
    there = [c["login"] for c in gh.pages(f"/repos/{name}/collaborators?affiliation=all")
             if any(c.get("permissions", {}).get(p) for p in ("triage", "push", "maintain", "admin"))]
    asked = [i["invitee"]["login"] for i in gh.pages(f"/repos/{name}/invitations") if i.get("invitee") and i.get("permissions") != "read"]
    others = sorted({p for p in there + asked if p not in meant})
    if not others:
        gh.note(NAMES["people"], True, "only you, and what acts for you: your agents and the dashboard")
        return
    # (the run's log is public, the note is not)
    gh.note(NAMES["people"], False, f"{', '.join(others)} can too: remove them under Settings, Collaborators, or name them in standard.toml, [people]")
    raise Trouble(f"{len(others)} {'account' if len(others) == 1 else 'accounts'} besides the owner can write to it: see its page on the dashboard, "
                  "or its Settings, Collaborators. Who is meant to goes into standard.toml, [people] may_write")


def step_security(gh: GitHub, repo: dict, std: dict, skip: set[str]) -> None:
    sec, name = std["security"], repo["full_name"]
    if sec.get("vulnerability_alerts") and gh.get(f"/repos/{name}/vulnerability-alerts", ok404=True) is None:
        gh.write("PUT", f"/repos/{name}/vulnerability-alerts", what="security: enable Dependabot alerts")
    if repo["private"] or "secret_scanning" in skip:
        return
    if sec.get("private_vulnerability_reporting"):
        cur = gh.get(f"/repos/{name}/private-vulnerability-reporting", ok404=True) or {}
        if not cur.get("enabled"):
            gh.write("PUT", f"/repos/{name}/private-vulnerability-reporting", what="security: private vulnerability reporting")
    sa = repo.get("security_and_analysis") or {}
    change = {}
    for key in ("secret_scanning", "secret_scanning_push_protection"):
        if sec.get(key) and (sa.get(key) or {}).get("status") != "enabled":
            change[key] = {"status": "enabled"}
    if change:
        gh.write("PATCH", f"/repos/{name}", {"security_and_analysis": change}, "security: " + ", ".join(change))


def merge_anyway(gh: GitHub) -> list[int] | None:
    """The Apps that may merge what standards or GitHub could not finish: the dashboard's, where the owner
    turned that on in its Settings. None where the dashboard has never said: then what is there stays.

    The dashboard cannot change a branch rule, it can only say what it wants. Nor can it let a stranger's App
    in: GitHub refuses one that the owner did not install on the repository (step_ruleset). Whose App it is
    cannot be asked: the dashboard's is private, and GitHub shows it to no token but its own."""
    kept = gh.get(f"/repos/{STANDARDS_REPO}/actions/variables/{ANYWAY}", ok404=True)
    if not kept:
        return None
    try:
        said = json.loads(kept["value"])
        app, on = said["app"], said["on"]
        if type(app) is not int or type(on) is not bool:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise Trouble(f"the variable {ANYWAY} is not as the dashboard writes it; turn \"Merge anyway\" off and on in its Settings") from None
    return [app] if on else []


def dashboard_gate(gh: GitHub, address: str | None = None, sleep=time.sleep) -> tuple[int, set[str], bool] | None:
    """The App whose check says at once what the job `ci / required` would say once it has a machine, and the repositories
    it says it in, as the dashboard wrote them down (dashboard/gate.go); and whether they ask for its word on the review as well, which
    the owner switches in its Settings (dashboard/review.go). None while the dashboard does not answer: then
    the rule asks for the job's own check again, which needs nobody."""
    address = os.environ.get("STANDARDS_DASHBOARD", "") if address is None else address
    kept = gh.get(f"/repos/{STANDARDS_REPO}/actions/variables/{GATE}", ok404=True)
    if not kept or not address:
        return None
    try:
        said = json.loads(kept["value"])
        app, repos, review = said["app"], set(said["repos"]), said.get("review", False)
        if type(app) is not int or type(review) is not bool:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise Trouble(f"the variable {GATE} is not as the dashboard writes it") from None
    for n in range(4 if repos else 0):  # (it is away for some seconds when it is updated)
        try:
            with urllib.request.urlopen(urllib.request.Request(address.rstrip("/") + "/hooks/gate", headers={"User-Agent": "repository-standards"}), timeout=10) as r:
                if r.status == 200 and r.read(16).strip() == b"ok":  # (and not a sign-in's page)
                    return app, repos, review
        except (OSError, ValueError):
            pass
        sleep(5 * n)
    return None


def desired_ruleset(std: dict, apps: list[int] = (), gate: int | None = None, review: bool = False) -> dict:
    rs = std["ruleset"]
    # Without the dashboard nobody could say that a review was made, so nobody is asked.
    checks = [{"context": rs["dashboard_check"], "integration_id": gate}] if gate else [{"context": rs["required_check"], "integration_id": rs["github_actions_app_id"]}]
    if gate and review:
        checks.append({"context": rs["review_check"], "integration_id": gate})
    return {
        "name": rs["name"], "target": "branch", "enforcement": "active",
        # The dashboard's App, for "Merge anyway": through a pull request only, never by a push.
        "bypass_actors": [{"actor_id": a, "actor_type": "Integration", "bypass_mode": "pull_request"} for a in apps],
        "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
        "rules": [
            {"type": "deletion"},
            {"type": "non_fast_forward"},
            {"type": "required_linear_history"},
            {"type": "pull_request", "parameters": {
                "required_approving_review_count": 0, "dismiss_stale_reviews_on_push": False,
                "require_code_owner_review": False, "require_last_push_approval": False,
                "required_review_thread_resolution": False, "allowed_merge_methods": ["squash"]}},
            {"type": "required_status_checks", "parameters": {
                "strict_required_status_checks_policy": False, "do_not_enforce_on_create": False,
                "required_status_checks": checks}},
        ],
    }


def normalize_rules(rules: list[dict]) -> str:
    out = []
    for r in rules:
        p = dict(r.get("parameters") or {})
        if r["type"] == "pull_request":
            p = {k: p.get(k) for k in ("required_approving_review_count", "allowed_merge_methods")}
        if r["type"] == "required_status_checks":
            p = {"checks": sorted((c["context"], c.get("integration_id")) for c in p.get("required_status_checks", []))}
        out.append((r["type"], json.dumps(p, sort_keys=True)))
    return json.dumps(sorted(out))


def called(gh: GitHub, repo: dict) -> str:
    """Which standards repository the default branch of this one calls (owner/name), or nothing."""
    m = standard.CALLS.search(content_of(gh, repo["full_name"], ".github/workflows/ci.yml", repo["default_branch"])[0] or "")
    return m[1] if m else ""


def may_move(gh: GitHub, repo: dict, std: dict, held: list[dict]) -> str:
    """Why a repository that calls another standards does not come over yet, or nothing: one goes first, and the others
    follow once its main is green here. What nobody has tried is then tried on one repository and not on all."""
    said = std.get("move", {}).get("first")
    # (Who said which one goes first waits for that one, and not for one that had no CI and was green at once.)
    ours = [r for r in held if r["name"] != repo["name"] and (not said or said in (r["name"], repo["name"]) or said not in [h["name"] for h in held]) and called(gh, r) == STANDARDS_REPO]
    for r in ours:
        runs = (gh.get(f"/repos/{r['full_name']}/actions/workflows/ci.yml/runs?branch={urllib.parse.quote(r['default_branch'])}&status=completed&per_page=5", ok404=True) or {}).get("workflow_runs", [])
        since = gh.get(f"/repos/{r['full_name']}/commits?path=.github/workflows/ci.yml&sha={urllib.parse.quote(r['default_branch'])}&per_page=1", ok404=True) or []
        moved = since[0]["commit"]["committer"]["date"] if since else ""
        if any(x["conclusion"] == "success" and x["created_at"] >= moved for x in runs):
            return ""
    first = said or min(held, key=lambda r: (r["private"], r.get("size", 0)))["name"]
    if repo["name"] == first and (said or not ours):
        return ""
    return f"it calls {called(gh, repo)} and comes over once {ours[0]['name'] if ours else first} is green here"


def uses_pipeline(workflow: str | None) -> bool:
    return bool(workflow) and re.search(
        r"uses:\s*(\./|" + re.escape(STANDARDS_REPO) + r"/)\.github/workflows/standards\.yml", workflow) is not None


def pipeline_ready(gh: GitHub, repo: dict) -> tuple[bool, str]:
    """Whether requiring `ci / required` can be met. It can once the default branch calls the
    shared pipeline, or when it has no workflows at all (the stub's own pull request then
    produces the check). A repository with other CI keeps its old protection until then, or
    requiring a check its CI does not produce would lock every pull request.

    It can also be met while a migration is under way: an open pull request from a branch of the
    repository itself (not a fork, and not this reconciler's own `standard/files` branch) whose
    `ci.yml` calls the pipeline. That pull request produces `ci / required` but not the old CI's
    checks, so the old protection would keep it from ever merging."""
    name, branch = repo["full_name"], repo["default_branch"]
    stub, _ = content_of(gh, name, ".github/workflows/ci.yml", branch)
    if uses_pipeline(stub):
        return True, ""
    listing = gh.get(f"/repos/{name}/contents/.github/workflows?ref={urllib.parse.quote(branch)}", ok404=True)
    if not listing:
        return True, ""
    for pr in gh.get(f"/repos/{name}/pulls?state=open&per_page=100", ok404=True) or []:
        head = pr.get("head") or {}
        if (head.get("repo") or {}).get("full_name") != name or head.get("ref") == BRANCH:
            continue
        if uses_pipeline(content_of(gh, name, ".github/workflows/ci.yml", head["sha"])[0]):
            return True, f"#{pr['number']} brings the shared pipeline"
    return False, "its CI is not the shared pipeline yet (merge the stub or the standards pull request first)"


def step_ruleset(gh: GitHub, repo: dict, std: dict) -> None:
    name, rs = repo["full_name"], std["ruleset"]
    ready, why = pipeline_ready(gh, repo)
    if not ready:
        print(f"    ! ruleset: waiting: {why}")
        gh.note(NAMES["ruleset"], False, why)
        return
    if why:
        print(f"    ruleset: {why}")
    try:
        existing = gh.get(f"/repos/{name}/rulesets?includes_parents=false")
    except GitHubError as e:
        if e.status == 403:
            print(f"    ! ruleset: not available ({e}); make the repository public or upgrade the plan")
            gh.note(NAMES["ruleset"], True, "GitHub offers a private repository no rules on this plan")
            return
        raise
    mine = next((r for r in existing if r["name"] == rs["name"]), None)
    full = gh.get(f"/repos/{name}/rulesets/{mine['id']}") if mine else {}
    through = [(a.get("actor_type"), a.get("bypass_mode"), a.get("actor_id") or 0) for a in full.get("bypass_actors") or []]
    apps = gh.anyway
    if apps is None:  # nobody has said: an App that is let through as this lets one through stays, and nobody else
        apps = [n for kind, mode, n in through if (kind, mode) == ("Integration", "pull_request")]

    gate = gh.gate[0] if gh.gate and name in gh.gate[1] else None

    review = gate is not None and gh.gate[2]

    def hold(apps: list[int], gate: int | None) -> None:
        want = desired_ruleset(std, apps, gate, review)
        if mine is None:
            gh.write("POST", f"/repos/{name}/rulesets", want, f"ruleset: create '{rs['name']}'")
            return
        same = (full.get("enforcement") == "active" and sorted(through) == sorted(("Integration", "pull_request", a) for a in apps)
                and normalize_rules(full.get("rules", [])) == normalize_rules(want["rules"])
                and full.get("conditions", {}).get("ref_name", {}).get("include") == ["~DEFAULT_BRANCH"])
        if not same:
            gh.write("PUT", f"/repos/{name}/rulesets/{mine['id']}", want, f"ruleset: update '{rs['name']}'")

    try:
        hold(apps, gate)
    except GitHubError as e:
        if e.status != 422 or not apps and not gate:
            raise
        # GitHub knows an App only where it is installed. The rule itself holds all the same.
        print(f"    ! ruleset: without the dashboard: is its App installed here? ({e})")
        apps = []
        hold(apps, None)
    for old in existing:
        if old["name"] in rs.get("replaces", []):
            gh.write("DELETE", f"/repos/{name}/rulesets/{old['id']}", what=f"ruleset: remove '{old['name']}' (replaced)")
    if rs.get("remove_branch_protection"):
        branch = repo["default_branch"]
        if gh.get(f"/repos/{name}/branches/{branch}/protection", ok404=True) is not None:
            gh.write("DELETE", f"/repos/{name}/branches/{branch}/protection",
                     what=f"ruleset: remove classic protection of {branch} (replaced)")
    gh.note(NAMES["ruleset"], True, apps=apps)  # the dashboard shows whether its App is among them


def step_secrets(gh: GitHub, repo: dict, std: dict) -> None:
    if not std["secrets"]["copy"]:
        return
    name = repo["full_name"]
    values = {k: os.environ[k] for k in std["secrets"]["copy"] if os.environ.get(k)}
    if not values:
        return  # none of them is set here
    digest = hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()[:16]
    var = gh.get(f"/repos/{name}/actions/variables/STANDARD_SECRETS", ok404=True)
    if var and var.get("value") == digest:
        return
    key = gh.get(f"/repos/{name}/actions/secrets/public-key")
    for k, v in values.items():
        gh.write("PUT", f"/repos/{name}/actions/secrets/{k}",
                 {"encrypted_value": sealed.seal(key["key"], v) if gh.apply else "", "key_id": key["key_id"]},
                 f"secrets: set {k}")
    body = {"name": "STANDARD_SECRETS", "value": digest}
    if var:
        gh.write("PATCH", f"/repos/{name}/actions/variables/STANDARD_SECRETS", body, "secrets: record version")
    else:
        gh.write("POST", f"/repos/{name}/actions/variables", body, "secrets: record version")


def content_of(gh: GitHub, name: str, path: str, ref: str) -> tuple[str | None, str | None]:
    got = gh.get(f"/repos/{name}/contents/{urllib.parse.quote(path)}?ref={urllib.parse.quote(ref)}", ok404=True)
    if not got or isinstance(got, list):
        return None, None
    return base64.b64decode(got["content"]).decode(errors="replace"), got["sha"]


def file_modes(gh: GitHub, name: str, ref: str) -> dict[str, str]:
    """Path → git mode (100644, or 100755 for an executable) of every file on a branch."""
    tree = gh.get(f"/repos/{name}/git/trees/{urllib.parse.quote(ref)}?recursive=1", ok404=True) or {}
    return {t["path"]: t["mode"] for t in tree.get("tree", []) if t.get("type", "blob") == "blob"}


def mode_of(src: str) -> str:
    """A managed file is executable where it lands when its template is (the pre-push hook)."""
    return "100755" if os.access(ROOT / src, os.X_OK) else "100644"


def license_text(std: dict, year: int) -> str:
    return (ROOT / "reconcile/LICENSE.txt").read_text().format(year=year, holder=std["audit"].get("license_holder") or std["owner"])


def step_start(gh: GitHub, repo: dict, std: dict) -> None:
    """A repository without any workflow is given the standard's files on its default branch at once: there is no
    check yet that a pull request could pass, and no rule yet that asks for one. An empty one gets its first
    commit this way. Where other CI is, or the branch is protected already, the pull request of `files` brings them."""
    name, base = repo["full_name"], repo["default_branch"]
    files = std.get("repos", {}).get(repo["name"], {}).get("files") or std["files"]
    if gh.get(f"/repos/{name}/contents/.github/workflows?ref={urllib.parse.quote(base)}", ok404=True):
        return
    for n in range(3):
        ref = gh.get(f"/repos/{name}/git/ref/heads/{urllib.parse.quote(base)}", ok404=True)
        modes = file_modes(gh, name, base) if ref else {}
        todo = [(d, (ROOT / s).read_text(), mode_of(s)) for s, d in files.items()]
        if not any(re.match(r"(LICEN[SC]E|COPYING)", p, re.I) for p in modes):
            todo.append(("LICENSE", license_text(std, datetime.now().year), "100644"))
        try:
            if not ref:  # git's own API has nothing to build on before there is a commit
                first = gh.write("PUT", f"/repos/{name}/contents/LICENSE", {"message": "Start with the standard's licence", "content": base64.b64encode(todo[-1][1].encode()).decode()}, "start: the first commit")
                head, todo = ((first or {}).get("commit") or {}).get("sha"), todo[:-1]
            else:
                head = ref["object"]["sha"]
            tree = gh.write("POST", f"/repos/{name}/git/trees", {"base_tree": gh.get(f"/repos/{name}/git/commits/{head}")["tree"]["sha"] if head else None,
                            "tree": [{"path": d, "mode": m, "type": "blob", "content": w} for d, w, m in todo]}, "start: " + ", ".join(d for d, _, _ in todo))
            commit = gh.write("POST", f"/repos/{name}/git/commits", {"message": "Use the shared pipeline\n\nBrought by the standards reconciler.", "tree": (tree or {}).get("sha"), "parents": [head]}, "start: commit")
            gh.write("PATCH", f"/repos/{name}/git/refs/heads/{urllib.parse.quote(base)}", {"sha": (commit or {}).get("sha")}, f"start: on {base}")
            return
        except GitHubError as e:
            if e.status not in (403, 409, 422):
                raise
            # Somebody pushed meanwhile, which is how a repository with code in it begins; or it is protected.
            print(f"    ! start: {e}")
            time.sleep(2 * n)


def passed(gh: GitHub, name: str, sha: str, check: str) -> bool:
    """Whether a job of GitHub Actions with this name passed on a commit. (Asked of Actions: the token may not read
    the checks of a private repository.)"""
    for run in (gh.get(f"/repos/{name}/actions/runs?head_sha={sha}&event=pull_request", ok404=True) or {}).get("workflow_runs", []):
        jobs = (gh.get(f"/repos/{name}/actions/runs/{run['id']}/jobs?per_page=100", ok404=True) or {}).get("jobs", [])
        if any(j["name"] == check and j["conclusion"] == "success" for j in jobs):
            return True
    return False


def merge_ours(gh: GitHub, repo: dict, std: dict, number: int, managed: set[str]) -> bool:
    """The reconciler's own pull request merges by itself once the gate passed, while it holds nothing but the
    files the standard keeps."""
    name = repo["full_name"]
    pr = gh.get(f"/repos/{name}/pulls/{number}", ok404=True) or {}
    sha = (pr.get("head") or {}).get("sha")
    if not sha or pr.get("mergeable") is False or not {f["filename"] for f in gh.get(f"/repos/{name}/pulls/{number}/files?per_page=100", ok404=True) or [{"filename": ""}]} <= managed:
        return False
    if not passed(gh, name, sha, std["ruleset"]["required_check"]):
        return False
    try:
        gh.write("PUT", f"/repos/{name}/pulls/{number}/merge", {"merge_method": "squash", "sha": sha}, f"files: merge #{number}, whose checks passed")
    except GitHubError as e:
        if e.status not in (405, 409, 422):
            raise
        print(f"    ! files: #{number} is not merged yet ({e})")  # the next run tries again
        return False
    return True


def step_files(gh: GitHub, repo: dict, std: dict) -> None:
    name, base = repo["full_name"], repo["default_branch"]
    files = std.get("repos", {}).get(repo["name"], {}).get("files") or std["files"]
    if (now := called(gh, repo)) and now != STANDARDS_REPO and (waits := may_move(gh, repo, std, gh.held() or [repo])):
        print(f"    files: waits, {waits}")
        gh.note(NAMES["files"], False, waits)
        return
    base_modes = file_modes(gh, name, base)
    stale = []  # (dest, content, mode): what the default branch doesn't have as the standard does
    for src, dest in files.items():
        want, mode = (ROOT / src).read_text(), mode_of(src)
        have, _ = content_of(gh, name, dest, base)
        if have != want or base_modes.get(dest, mode) != mode:
            stale.append((dest, want, mode))
    prs = gh.get(f"/repos/{name}/pulls?state=open&head={repo['owner']['login']}:{BRANCH}") or []
    if not stale:
        # The files reached the default branch another way: the reconciler's pull request is moot.
        for pr in prs:
            gh.write("PATCH", f"/repos/{name}/pulls/{pr['number']}", {"state": "closed"},
                     f"files: close #{pr['number']} (already up to date)")
            gh.write("DELETE", f"/repos/{name}/git/refs/heads/{BRANCH}", what=f"files: delete branch {BRANCH}")
        return
    ref = gh.get(f"/repos/{name}/git/ref/heads/{urllib.parse.quote(BRANCH)}", ok404=True)
    branch_exists = ref is not None
    # One that conflicts with the default branch can only be merged when it starts from there again, and one
    # without a pull request is what an earlier one left: it starts from there too.
    again = not prs or (gh.get(f"/repos/{name}/pulls/{prs[0]['number']}", ok404=True) or {}).get("mergeable") is False
    if branch_exists and not again:
        head = ref["object"]["sha"]
        branch_modes = file_modes(gh, name, BRANCH)
        todo = [(d, w, m) for d, w, m in stale
                if content_of(gh, name, d, BRANCH)[0] != w or branch_modes.get(d, m) != m]
    else:
        head = gh.get(f"/repos/{name}/git/ref/heads/{urllib.parse.quote(base)}")["object"]["sha"]
        todo = stale
    if todo:
        # One commit through git's data API: unlike the contents API it keeps a file's mode, and the
        # hook must be executable for git to run it.
        base_tree = gh.get(f"/repos/{name}/git/commits/{head}")["tree"]["sha"]
        tree = gh.write("POST", f"/repos/{name}/git/trees", {
            "base_tree": base_tree,
            "tree": [{"path": d, "mode": m, "type": "blob", "content": w} for d, w, m in todo]},
            "files: " + ", ".join(d for d, _, _ in todo))
        commit = gh.write("POST", f"/repos/{name}/git/commits", {
            "message": "Keep " + ", ".join(d for d, _, _ in todo) + " as the standard has them",
            "tree": (tree or {}).get("sha"), "parents": [head]}, "files: commit")
        sha = (commit or {}).get("sha")
        if branch_exists:
            gh.write("PATCH", f"/repos/{name}/git/refs/heads/{BRANCH}", {"sha": sha, **({"force": True} if again else {})}, f"files: update {BRANCH}")
        else:
            gh.write("POST", f"/repos/{name}/git/refs", {"ref": f"refs/heads/{BRANCH}", "sha": sha},
                     f"files: branch {BRANCH}")
    if prs and not todo and merge_ours(gh, repo, std, prs[0]["number"], set(files.values())):
        return
    if not prs:
        dests = [d for d, _, _ in stale]
        made = gh.write("POST", f"/repos/{name}/pulls", {
            "title": "Use the shared pipeline" if ".github/workflows/ci.yml" in dests else "Keep the standard's files up to date",
            "head": BRANCH, "base": base,
            "body": ("Brings the files the repository standard keeps identical everywhere up to date: "
                     + ", ".join(f"`{d}`" for d in dests) + ".\n\nThe pipeline itself lives in "
                     f"[{STANDARDS_REPO}](https://github.com/{STANDARDS_REPO}); it finds this "
                     "repository's tests by itself, and what it cannot see goes in `tests/ci.toml`. "
                     "`.githooks/pre-push` runs `standards check` before a push.\n\n"
                     "Opened by the standards reconciler.")}, "files: open pull request")
    files_note(gh, stale, prs, (made or {}).get("number") if not prs else None)


def files_note(gh: GitHub, stale: list, prs: list, number: int | None) -> None:
    n = prs[0]["number"] if prs else number
    gh.note(NAMES["files"], False, f"{', '.join(d for d, _, _ in stale)}: " + (f"pull request #{n} brings {'it' if len(stale) == 1 else 'them'}" if n else "a pull request brings them"))


def when(text: str) -> float:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def step_leftovers(gh: GitHub, repo: dict, std: dict, now: float | None = None) -> None:
    """Branches that nobody needs any more. Those of standards' own: what `standards run --on ci` made for a run and could
    not take away again, after a day; the pictures of a pull request, two weeks after it ended. Anybody else's: one whose
    pull request ended with what the branch holds, after a day; and one that nobody pushed to for two weeks, where no
    pull request has it. GitHub deletes the branch of a pull request that is merged by itself, and no other. `[branches] keep` names those that are meant to stay."""
    name, now, keep = repo["full_name"], now or time.time(), std["branches"]["keep"]
    for ref in gh.get(f"/repos/{name}/git/matching-refs/heads/standards/pictures-", ok404=True) or []:
        number = ref["ref"].rpartition("-")[2]
        pull = gh.get(f"/repos/{name}/pulls/{number}", ok404=True) if number.isdigit() else {}
        if pull is None or pull.get("closed_at") and now - when(pull["closed_at"]) > IDLE_S:
            gh.write("DELETE", f"/repos/{name}/git/{ref['ref']}", what=f"branch {ref['ref'].removeprefix('refs/heads/')}: its pull request ended")
    for ref in gh.get(f"/repos/{name}/git/matching-refs/heads/standards/run-", ok404=True) or []:
        commit = gh.get(f"/repos/{name}/git/commits/{ref['object']['sha']}")
        if now - when(commit["committer"]["date"]) > ENDED_S:
            gh.write("DELETE", f"/repos/{name}/git/{ref['ref']}", what=f"branch {ref['ref'].removeprefix('refs/heads/')}: its run is over")

    others = [b for b in gh.pages(f"/repos/{name}/branches") if b["name"] != repo["default_branch"] and not b.get("protected") and not b["name"].startswith("standards/")
              and not any(fnmatch.fnmatchcase(b["name"], k) for k in keep)]
    if not others:
        return
    # What an open pull request comes from or goes into stays, however old it is.
    needed = {p[side]["ref"] for p in gh.pages(f"/repos/{name}/pulls?state=open") for side in ("head", "base")}
    for branch in others:
        if branch["name"] in needed:
            continue
        at, sha, quoted = branch["name"], branch["commit"]["sha"], urllib.parse.quote(branch["name"], safe="/")
        pulls = gh.get(f"/repos/{name}/pulls?state=closed&head={urllib.parse.quote(repo['owner']['login'] + ':' + at, safe='')}") or []
        # (Only where the branch is still what the pull request had: GitHub keeps that with the pull request for good, and
        # its page has a button that brings the branch back. What was pushed afterwards is nowhere else.)
        ended = next((p for p in pulls if p["head"]["sha"] == sha and p.get("closed_at")), None)
        if ended:
            if now - when(ended["closed_at"]) > ENDED_S:
                gh.write("DELETE", f"/repos/{name}/git/refs/heads/{quoted}", what=f"branch {at}: pull request #{ended['number']} ended (it was {sha})")
            continue
        # When it was pushed, and not when its commit was made: a branch can begin at an old one.
        pushes = gh.get(f"/repos/{name}/activity?ref={urllib.parse.quote('refs/heads/' + at, safe='')}&per_page=1", ok404=True) or []
        if pushes and now - when(pushes[0]["timestamp"]) > IDLE_S:
            gh.write("DELETE", f"/repos/{name}/git/refs/heads/{quoted}", what=f"branch {at}: no pull request, and nobody pushed to it for two weeks (it was {sha})")


def checkable(name: str, paths: list[str], about: dict) -> dict[str, bool]:
    """What of `[audit.checkable]` is asked of this repository, which has these files, and whether it is there."""
    def some(patterns: list[str], among: list[str]) -> bool:
        return any(fnmatch.fnmatchcase(p, x) for p in among for x in patterns)

    own = [p for p in paths if not some(about["apart"], [p])]
    is_ = {"screens": some(about["screens"], own)}
    is_["data"] = is_["screens"] and some(about["data"], own)
    return {w["name"]: some(w["any"], paths) for w in about["wants"] if is_[w["when"]] and name in about.get("only", {}).get(w["name"], [name])}


def step_audit(gh: GitHub, repo: dict, std: dict) -> None:
    name, aud = repo["full_name"], std["audit"]
    tree = gh.get(f"/repos/{name}/git/trees/{repo['default_branch']}?recursive=1", ok404=True) or {"tree": []}
    paths = [t["path"] for t in tree.get("tree", [])]
    missing = []
    exempt = set(std.get("repos", {}).get(repo["name"], {}).get("audit_exempt", []))
    for entry in aud["required"]:
        if entry in exempt:
            continue
        options = [o.strip() for o in entry.split("|")]
        there = any(any(fnmatch.fnmatchcase(p, o) for p in paths) for o in options)
        gh.note(entry.replace(" | ", " or "), there, "" if there else "missing")
        if not there:
            missing.append(entry.replace(" | ", " or "))
    if "LICENSE" in paths:
        text, _ = content_of(gh, name, "LICENSE", repo["default_branch"])
        holder = aud.get("license_holder", "")
        if text and (aud["license_kind"] not in text or holder not in text):
            missing.append(f"LICENSE as {aud['license_kind']}" + (f", copyright {holder}" if holder else ""))
            gh.note("The licence", False, f"it is not the {aud['license_kind']}" + (f" of {holder}" if holder else ""))
    gh.note("A description", bool(repo.get("description")), "" if repo.get("description") else "one sentence on the repository's page at GitHub (About)")
    if not repo.get("description"):
        missing.append("A description: one sentence on the repository's page at GitHub (About)")
    unchecked = []
    for want, there in checkable(repo["name"], paths, aud["checkable"]).items():
        if want not in exempt:
            gh.note(want, there, "" if there else "no file says that it is there")
            unchecked += [] if there else [want]
    issues = gh.get(f"/repos/{name}/issues?state=open&creator={repo['owner']['login']}&per_page=100")
    issue = next((i for i in issues if i["title"] == ISSUE_TITLE and "pull_request" not in i), None)
    if not missing and not unchecked:
        if issue:
            gh.write("PATCH", f"/repos/{name}/issues/{issue['number']}", {"state": "closed", "state_reason": "completed"},
                     "audit: close the standards issue (all there)")
        return
    asked = f"https://github.com/{STANDARDS_REPO}/blob/main"
    body = ""
    if missing:
        body += ("This repository is missing what the repository standard asks of every repository "
                 f"([standard.toml]({asked}/standard.toml)):\n\n" + "".join(f"- [ ] {m}\n" for m in missing) + "\n")
    if unchecked:
        body += ("An agent cannot check everything here by itself. As far as the names of its files tell, this is missing "
                 f"([what each one is]({asked}/agents/skills/repo-standards/SKILL.md#an-agent-can-check-all-of-it)):\n\n"
                 + "".join(f"- [ ] {m}\n" for m in unchecked) + "\n")
    missing += unchecked
    body += ("The `repo-standards` skill adds them. This issue closes itself once nothing is missing.")
    if issue is None:
        gh.write("POST", f"/repos/{name}/issues", {"title": ISSUE_TITLE, "body": body},
                 f"audit: open issue ({len(missing)} missing: {', '.join(missing)})")
    elif issue["body"] != body:
        gh.write("PATCH", f"/repos/{name}/issues/{issue['number']}", {"body": body},
                 f"audit: update issue ({len(missing)} missing)")


def keep_checklist(gh: GitHub, repo: dict) -> None:
    """What was found, as a variable of the repository, for the dashboard's page of it."""
    path, value = f"/repos/{repo['full_name']}/actions/variables", json.dumps(gh.said, separators=(",", ":"))
    have = gh.get(f"{path}/{CHECKLIST}", ok404=True)
    if have and have.get("value") == value:
        return
    changes = gh.changes  # a note about the repository is no change to it
    if have:
        gh.write("PATCH", f"{path}/{CHECKLIST}", {"name": CHECKLIST, "value": value}, "checklist: update")
    else:
        gh.write("POST", path, {"name": CHECKLIST, "value": value}, "checklist: write")
    gh.changes = changes


# ---------------------------------------------------------------------------------------------

def still_there(gh: GitHub, name: str) -> dict | None:
    """The whole repository; None for one that was deleted since the run was asked for, which leaves nothing to do."""
    try:
        return gh.get(f"/repositories/{number}" if (number := name.split("/")[1].removeprefix("id:")) != name.split("/")[1] else f"/repos/{name}")
    except GitHubError as e:
        if e.status != 404:
            raise
        print("::notice title=A repository is gone::It was deleted, or renamed, since this run was asked for.")
        return None


def step_night(gh: GitHub, repo: dict, now: float | None = None) -> None:
    """The night of a repository that had none: the webhook starts them all, and where there is no webhook, or it
    did not come through, this does. One night is enough, so it looks before it starts one."""
    name, base, now = repo["full_name"], repo["default_branch"], now or time.time()
    if not uses_pipeline(content_of(gh, name, ".github/workflows/ci.yml", base)[0]):
        return
    since = datetime.fromtimestamp(now - NIGHT_S, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    runs = gh.pages_of(f"/repos/{name}/actions/workflows/ci.yml/runs?branch={urllib.parse.quote(base)}&created=%3E%3D{since}", "workflow_runs")
    # A run that waits for GitHub to begin it has the workflow's name and not yet its own: starting another would only be one more that waits.
    if not any(r["event"] == "schedule" or r["event"] == "workflow_dispatch" and (r["display_title"] == "Nightly" or r.get("status") == "queued" and r["display_title"] == r.get("name"))
               for r in runs):
        gh.write("POST", f"/repos/{name}/actions/workflows/ci.yml/dispatches", {"ref": base, "inputs": {"mode": "nightly"}}, "night: there was none")
        return
    check_night(gh, repo, now)


AGAIN_S = 30 * 60  # a check that standards could not finish is left to the dashboard for so long, which is sooner


def check_night(gh: GitHub, repo: dict, now: float) -> None:
    """A night that failed is checked again, without a merge, when standards itself has a newer version: the failure may
    have been its own. And when the last check could not be finished. What a merge fixes is checked by the
    repository's own run (ARCHITECTURE.md § After a failed night)."""
    name, base = repo["full_name"], repo["default_branch"]
    issue = None if repo.get("has_issues") is False else next((i for i in gh.pages(f"/repos/{name}/issues?state=open") if "pull_request" not in i
                  and (i.get("body") or "").startswith(night.MARK) and (i.get("user") or {}).get("type") == "Bot"), None)
    state = night.read(issue["body"]) if issue else None
    if not state or not state["left"]:
        return
    runs = gh.call("GET", f"/repos/{name}/actions/workflows/ci.yml/runs?event=workflow_dispatch&per_page=50")["workflow_runs"]
    of_nights = [r for r in runs if r["display_title"] == "Nightly" or r["display_title"].startswith(night.TITLE)]
    if any(r["status"] != "completed" for r in of_nights):
        return
    last = next((r for r in of_nights if r["display_title"].startswith(night.TITLE) and r["created_at"] > state["ended"]), None)
    tag = gh.call("GET", f"/repos/{STANDARDS_REPO}/commits/v2", ok404=True) if name != STANDARDS_REPO else None
    newer = bool(tag and state.get("standards")) and tag["sha"] != state["standards"]
    if newer and last and last["conclusion"] == "cancelled":  # somebody did not want it
        newer = when(tag["commit"]["committer"]["date"]) > when(last["created_at"])
    held = bool(state.get("held")) and last and last["conclusion"] != "cancelled" and now - when(last["updated_at"]) > AGAIN_S
    if not newer and not held:
        return
    what = ", ".join(state["left"])
    try:
        gh.write("POST", f"/repos/{name}/actions/workflows/ci.yml/dispatches", {"ref": base, "inputs": {"suite": what, "night": str(state["run"])}},
                 f"night: checked again, {'with a newer standards' if newer else 'since the last check could not be finished'}: {what}")
    except GitHubError as e:
        if e.status != 422:
            raise
        print("    night: its ci.yml cannot check one yet, and the newest is on its way")  # (step files)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--repo", action="append", help="only these repositories (by name, or id:NUMBER)")
    ap.add_argument("--only", help="comma-separated steps: " + ",".join(STEPS))
    ap.add_argument("--standard", default=str(ROOT / "standard.toml"))
    args = ap.parse_args(argv)
    std = standard.read(Path(args.standard))
    gh = GitHub(app.given() or os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "", args.apply)
    gh.app = bool(app.given())
    steps = args.only.split(",") if args.only else list(STEPS)

    owner = std["owner"]
    mine = (ROOT / "framework.json").is_file()  # somebody's own copy, and not the framework itself

    if mine and "repositories" not in tomllib.loads(Path(args.standard).read_text()):
        print("Nobody has said yet which repositories are held to this: `standards setup` is asking.")
        return 0

    def everything() -> list[dict]:
        all_ = gh.pages_of("/installation/repositories?", "repositories") if gh.app else gh.pages("/user/repos?affiliation=owner&sort=full_name")
        return [r for r in all_ if r["owner"]["login"] == owner and not r.get("fork") and not r.get("archived") and r["full_name"] != STANDARDS_REPO and r["name"] != "standards-line"
                and standard.holds(std, r)]
    gh.held = functools.cache(everything)
    if args.repo:
        repos = [r for r in (still_there(gh, f"{owner}/{name}") for name in args.repo) if r]
    else:
        repos = gh.pages_of("/installation/repositories?", "repositories") if gh.app else gh.pages("/user/repos?affiliation=owner&sort=full_name")
    # (standards-line only carries what sessions ask, docs/machines.md: it has no code and no files to hold.)
    repos = [r for r in repos if r["owner"]["login"] == owner and not r.get("fork") and not r.get("archived") and r["name"] != "standards-line"]
    github.hides(repos)
    out = [r for r in repos if not standard.holds(std, r) and r["full_name"] != STANDARDS_REPO]
    repos = [r for r in repos if r not in out]
    # The list endpoint returns abbreviated repositories: no merge settings, no
    # security_and_analysis. Compare against the full object, or every run "changes" everything.
    if not args.repo:
        repos = [r for r in (still_there(gh, r["full_name"]) for r in repos) if r]

    failures = 0
    # One that its owner left out has nothing of the standard any more, however it was said: here, in a terminal or in the dashboard.
    for repo in out if mine and steps == list(STEPS) else ():
        if called(gh, repo).split("/")[0] != owner:
            continue
        print(f"{repo['full_name']} is left out: its workflow file, its rule and its checklist go")
        gh.changes += 1
        if args.apply:
            try:
                setup.leave(repo)
            except (github.Error, urllib.error.URLError) as e:
                failures += 1
                print(f"::error title={repo['name']}: leaving::{e}")
    if "ruleset" in steps:
        try:
            gh.anyway = merge_anyway(gh)
        except (GitHubError, Trouble) as e:
            failures += 1
            print(f"::error title=Merge anyway::{e}. Who is let through stays as it is.")
        try:
            gh.gate = dashboard_gate(gh)
        except (GitHubError, Trouble) as e:
            failures += 1
            print(f"::error title=The dashboard's check::{e}. The rules ask for the job's.")
    for repo in repos:
        skip = {"night" if x == "nightly" else x for x in std.get("repos", {}).get(repo["name"], {}).get("skip", [])}
        if repo["full_name"] == STANDARDS_REPO and mine:
            skip |= {"start", "ruleset", "secrets", "files", "night", "audit"}  # it takes its own new versions, and is no project
        print(f"{repo['full_name']} ({f"private, id:{repo['id']}" if repo['private'] else 'public'})")
        gh.said = []
        if not mine and repo["full_name"] != STANDARDS_REPO and content_of(gh, repo["full_name"], "framework.json", repo["default_branch"])[0]:
            print("    a standards of its owner's own: it holds the others, and nothing holds it")
            continue
        if not mine and (other := called(gh, repo)) and other != STANDARDS_REPO:
            print(f"    left to {other}, which it calls")  # its owner has a copy of their own by now, and two would undo each other's work
            continue
        for step in steps:
            if step in skip or step == "start" and "files" in skip:
                continue
            try:
                {"settings": lambda: step_settings(gh, repo, std),
                 "people": lambda: step_people(gh, repo, std),
                 "security": lambda: step_security(gh, repo, std, skip),
                 "start": lambda: step_start(gh, repo, std),
                 "ruleset": lambda: step_ruleset(gh, repo, std),
                 "secrets": lambda: step_secrets(gh, repo, std),
                 "files": lambda: step_files(gh, repo, std),
                 "leftovers": lambda: step_leftovers(gh, repo, std),
                 "night": lambda: step_night(gh, repo),
                 "audit": lambda: step_audit(gh, repo, std)}[step]()
                if step in NAMES and not any(x["name"] == NAMES[step] for x in gh.said):
                    gh.note(NAMES[step], True)
            except (GitHubError, Trouble) as e:
                failures += 1
                if not any(x["name"] == NAMES.get(step) and not x["ok"] for x in gh.said):
                    gh.note(NAMES.get(step, step), False, str(e))
                print(f"::error title={repo['name']}: {step}::{e}")
        if steps == list(STEPS):
            try:
                keep_checklist(gh, repo)
            except GitHubError as e:
                print(f"    ! checklist: {e}")
    print(f"\n{gh.changes} change(s) {'made' if args.apply else 'to make'}, {failures} failure(s), {len(repos)} repositories.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
