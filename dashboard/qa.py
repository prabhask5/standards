#!/usr/bin/env python3
"""Checks a dashboard that runs, through its API, against its own description and against GitHub.

    python3 dashboard/qa.py https://ci.example.com                      # reads only
    python3 dashboard/qa.py https://ci.example.com --press owner/name   # and presses what it can take back

It comes in as any app: with a token of Settings, API tokens, in STANDARDS_TOKEN (or --token, which other programs
of the computer can see). The token stays; whoever made it stops it. What it presses it makes itself (a branch with a pull request in that repository,
a run of one suite) and takes away again. It never merges, releases or moves anything, and it changes nothing
that was there. How the pages look is not its business: that is what /demo is for.

GitHub is asked with GITHUB_TOKEN or GH_TOKEN, or not at all without one.
"""

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


OPEN = urllib.request.build_opener(NoRedirect)


class Check:
    def __init__(self, address: str):
        self.address, self.token, self.bad, self.good = address.rstrip("/"), "", [], 0
        self.slow: list[tuple[float, str]] = []

    def ask(self, method: str, path: str, body=None, head=None, token=None, timeout=60):
        """The status, the headers and the text of an answer. `path` is under /api/v1, or begins with a slash."""
        url = self.address + (path if path.startswith("/") else "/api/v1/" + path)
        data = None if body is None else json.dumps(body).encode()
        r = urllib.request.Request(url, data, {"User-Agent": "standards-qa", **(head or {})}, method=method)
        if data is not None:
            r.add_header("Content-Type", "application/json")
        token = self.token if token is None else token
        if token:
            r.add_header("Authorization", "Bearer " + token)
        began = time.monotonic()
        try:
            with OPEN.open(r, timeout=timeout) as a:
                out = a.status, a.headers, a.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            out = e.code, e.headers, e.read().decode("utf-8", "replace")
        self.slow.append((time.monotonic() - began, f"{method} {path}"))
        return out

    def get(self, path: str):
        status, _, text = self.ask("GET", path)
        self.that(status == 200, f"GET {path}", f"answered {status} {text[:200]}")
        return json.loads(text) if status == 200 else None

    def that(self, ok, what: str, why: str = "") -> bool:
        if ok:
            self.good += 1
        else:
            self.bad.append(what)
            print(f"✗ {what}" + (f": {why}" if why else ""), flush=True)
        return bool(ok)

    def part(self, name: str):
        print(f"… {name}", flush=True)


def fits(value, schema: dict, defs: dict, at: str = "") -> str:
    """What is wrong with a value by its schema, or nothing. As much of JSON Schema as openapi.json uses."""
    if "$ref" in schema:
        return fits(value, defs[schema["$ref"].rsplit("/", 1)[1]], defs, at)
    if "anyOf" in schema:
        wrong = [fits(value, s, defs, at) for s in schema["anyOf"]]
        return "" if "" in wrong else wrong[0]
    if "enum" in schema and value not in schema["enum"]:
        return f"{at}: {value!r} is not one of {schema['enum']}"
    kinds = schema.get("type")
    if kinds:
        kinds = kinds if isinstance(kinds, list) else [kinds]
        real = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict, "null": type(None)}
        if not any(isinstance(value, real[k]) and not (k in ("integer", "number") and isinstance(value, bool)) for k in kinds):
            return f"{at}: {json.dumps(value)[:60]} is not {'/'.join(kinds)}"
    if isinstance(value, list):
        for i, x in enumerate(value):
            if wrong := fits(x, schema.get("items", {}), defs, f"{at}[{i}]"):
                return wrong
    if isinstance(value, dict):
        for name in schema.get("required", []):
            if name not in value:
                return f"{at}: {name} is missing"
        known, more = schema.get("properties", {}), schema.get("additionalProperties")
        for name, x in value.items():
            if name in known:
                wrong = fits(x, known[name], defs, f"{at}.{name}")
            elif isinstance(more, dict):
                wrong = fits(x, more, defs, f"{at}.{name}")
            else:
                wrong = f"{at}: {name} is not described"
            if wrong:
                return wrong
    return ""


def stranger(c: Check, api: dict) -> None:
    c.part("what somebody without a token gets")
    status, _, text = c.ask("GET", "/health", token="")
    c.that(status == 200 and text.strip() == "ok", "/health", f"{status} {text[:200]}")
    status, _, text = c.ask("GET", "instance", token="")
    c.that(status == 200 and '"api_version"' in text, "GET instance", f"{status} {text[:200]}: is a sign-in in front of /api/v1?")
    for path, methods in api["paths"].items():
        for method, op in methods.items():
            if op.get("security") == []:
                continue
            filled = re.sub(r"\{(\w+)\}", lambda m: {"number": "1", "id": "1", "job": "1"}.get(m[1], "x"), path)
            status, _, text = c.ask(method.upper(), filled, {} if method != "get" else None, token="")
            c.that(status == 401 and "signed_out" in text, f"{method.upper()} {path} without a token", f"{status} {text[:120]}")
    status, _, _ = c.ask("GET", "home", token="not-a-token")
    c.that(status == 401, "a token nobody gave out", str(status))
    status, _, _ = c.ask("POST", "/hooks/github", {"zen": "x"}, {"X-GitHub-Event": "ping", "X-Hub-Signature-256": "sha256=" + "0" * 64}, token="")
    c.that(status in (401, 403), "a webhook with a wrong signature", str(status))
    status, _, text = c.ask("GET", "/api/v1/../../settings.json", token="")
    c.that(status in (200, 301, 302, 307, 308, 400, 403, 404) and '"passcode"' not in text, "a path that climbs", str(status))


def demo(c: Check) -> None:
    c.part("the demo, for somebody who is not signed in")
    status, _, page = c.ask("GET", "/demo", token="")
    if not c.that(status == 200 and '="/demo/assets/' in page, "/demo is open", f"{status}: is a sign-in in front of it?"):
        return
    for path in re.findall(r'(?:src|href)="(/[^"]+)"', page):
        status, _, _ = c.ask("GET", path, token="")
        c.that(path.startswith("/demo/") and status == 200, f"the demo's {path}", str(status))
    status, head, _ = c.ask("GET", "/runs?state=failed", head={"Cookie": "standards-demo=1"}, token="")
    c.that(status == 302 and (head.get("Location") or "").endswith("/demo/runs?state=failed") or status in (302, 403), "a page while the demo is on", f"{status} {head.get('Location')}")
    status, _, text = c.ask("GET", "/demo/api/v1/home", token="")
    c.that('"needs"' not in text, "/demo has no API", text[:100])


def reads(c: Check, api: dict) -> dict:
    c.part("every page's data, against its description")
    defs = api["components"]["schemas"]

    def read(path: str):
        got = c.get(path)
        if got is None:
            return None
        want = path.split("?")[0].split("/")
        for p, methods in api["paths"].items():
            parts = p.removeprefix("/api/v1/").split("/")
            if len(parts) == len(want) and all(a == b or a.startswith("{") for a, b in zip(parts, want)) and "get" in methods:
                exact = parts == want
                schema = methods["get"]["responses"]["200"]["content"]["application/json"]["schema"]
                if exact or not any(q.removeprefix("/api/v1/").split("/") == want for q in api["paths"]):
                    wrong = fits(got, schema, defs)
                    c.that(not wrong, f"{path} is as it is described", wrong)
                    break
        else:
            c.that(False, f"{path} is described")
        return got

    all_ = {p: read(p) for p in ("session", "home", "repos", "pulls", "pulls/past?most=100", "runs?most=400", "tests?most=500", "standards", "machines", "iphone", "settings", "settings/hooks", "audit", "notices", "words")}
    if any(x is None for x in all_.values()):
        return all_
    for p in all_["pulls"]:
        at = f"pulls/{p['repo']}/{p['number']}"
        page = read(at)
        files = read(at + "/files")
        phone = read(at + "/iphone")
        for step in ((phone or {}).get("pictures") or {}).get("steps", [])[:2]:
            shot = (step.get("day") or step.get("night"))["now"]
            c.that(c.ask("GET", shot)[0] == 200, f"{at} has its picture of {step['name']}")
        if page and files is not None:
            c.that(page["pull"]["commit"] == p["commit"] or page["pull"]["updated"] >= p["updated"], f"{at} is the one of the list")
            c.that(len(files) == page["pull"]["files"] or page["pull"]["files"] > 300, f"{at} has all its files", f"{len(files)} of {page['pull']['files']}")
    for p in all_["pulls/past?most=100"]["pulls"][:5]:
        read(f"pulls/{p['repo']}/{p['number']}")
    for a in all_["iphone"]["apps"]:
        c.that(any(r["name"] == a["repo"] for r in all_["repos"]), f"the app {a['name']} is one of a repository that is watched")
        c.that(not a.get("icon") or c.ask("GET", a["icon"])[0] == 200, f"the app {a['name']} has its icon")
    kinds: dict[tuple, int] = {}
    for r in all_["runs?most=400"]["runs"]:
        kind = (r["repo"], r["mode"], r["state"])
        kinds[kind] = kinds.get(kind, 0) + 1
        if kinds[kind] > 1:
            continue
        run = read(f"runs/{r['repo']}/{r['id']}")
        if not run:
            continue
        read(f"runs/{r['repo']}/{r['id']}/live")
        name = f"run {r['repo']}/{r['id']} ({r['mode']}, {r['state']})"
        if run["state"] == "failed" and run["recorded"]:
            c.that(run["failures"] or run["broken"] or any(j["state"] == "failed" for j in run["jobs"]), f"{name} says what failed")
        if run["state"] == "standards":
            c.that(run["broken"] or run.get("incidents"), f"{name} says what held it up")
        for j in run["jobs"]:
            c.that(not j.get("ended") or j["ended"] >= j.get("started", j["queued"]) or run["attempt"] > 1, f"{name}: {j['name']} ends after it began")
            c.that("${{" not in j["name"], f"{name}: {j['name']} is a job there was")
        done = [j for j in run["jobs"] if j.get("ended") and j.get("started") and j["state"] in ("passed", "failed")]
        if done and sum(kinds.values()) % 6 == 0:
            log = read(f"runs/{r['repo']}/{r['id']}/jobs/{done[0]['id']}/log")
            c.that(log is None or log["text"], f"{name}: the log of {done[0]['name']} has words")
    for t in all_["tests?most=500"]["tests"][:25]:
        read(f"tests/{t['repo']}?" + urllib.parse.urlencode({"test": f"{t['suite']}::{t['id']}"}))
    for repo in ["", *[r["name"] for r in all_["repos"] if r["pipeline"] != "none"]]:
        for days in (0, 7, 30, 84):
            m = read(f"metrics?repo={repo}&days={days}&zone=-300")
            if m and m["runs"]:
                c.that(all(p["t"] <= time.time() + 60 for p in m["runs"]), f"metrics of {repo or 'all'} are of the past")
        read(f"runs?repo={repo}&state=failed&most=20")
    return all_


def rules(c: Check, all_: dict) -> None:
    c.part("the rules of the API")
    for path in ("home", "repos", "standards", "words"):
        _, head, _ = c.ask("GET", path)
        status, _, text = c.ask("GET", path, head={"If-None-Match": head.get("ETag") or "none"})
        if status == 200:  # it can have changed in between, once
            _, head, _ = c.ask("GET", path)
            status, _, text = c.ask("GET", path, head={"If-None-Match": head.get("ETag") or "none"})
        c.that(status == 304 and not text, f"{path} that did not change is a 304", str(status))
    for method, path, body, want, code in (
        ("GET", "nothing", None, 404, "not_there"),
        ("GET", "runs/nobody/nothing/1", None, 404, "not_there"),
        ("GET", "notices?after=yesterday", None, 400, "bad_request"),
        ("PUT", "settings", {"what": 1}, 400, "bad_request"),
        ("POST", "standards/channel", {"commit": "0" * 40}, None, None),
    ):
        status, _, text = c.ask(method, path, body)
        ok = status == want and f'"{code}"' in text if want else 400 <= status < 500
        c.that(ok, f"{method} {path} is refused as it should be", f"{status} {text[:160]}")
    for method, path, body in (
        ("GET", "tokens", None),
        ("GET", "devices", None),
        ("GET", "passkeys", None),
        ("POST", "session", {}),
        ("POST", "tokens", {"name": "made by a token"}),
        ("DELETE", "tokens/nothing", None),
        ("DELETE", "devices/nothing", None),
        ("DELETE", "devices", None),
        ("DELETE", "passkeys/nothing", None),
        ("PUT", "passcode", {}),
        ("POST", "passcode/check", {}),
        ("DELETE", "session", None),
    ):
        status, _, text = c.ask(method, path, body)
        c.that(status == 403 and '"browser_only"' in text, f"{method} {path} is not for a token", f"{status} {text[:160]}")
    status, head, _ = c.ask("GET", "words", head={"Origin": "https://evil.example.com", "Sec-Fetch-Site": "cross-site"}, token="")
    c.that(status in (401, 403) and not head.get("Access-Control-Allow-Origin"), "another site reads nothing", str(status))
    settings = all_["settings"]
    c.that(not settings["notify"]["token"], "the ntfy token is not told")
    hooks = all_["settings/hooks"]
    c.that(not hooks.get("trouble"), "GitHub's webhooks arrive", hooks.get("trouble", ""))
    home, pulls = all_["home"], all_["pulls"]
    ready = {(p["repo"], p["number"]) for p in pulls if p["merge"] in ("ready", "checking")}
    named = {(n["repo"], n["pull"]["number"]) for n in home["needs"] if n["kind"] == "merge"}
    c.that(len(ready ^ named) <= 1, "Home names what is ready", str(ready ^ named))  # (one may have changed between the two)
    c.that(all(n["link"].startswith("/") for n in home["needs"]), "what needs the owner leads to a page")


class Ear(threading.Thread):
    """The stream of events, as the page hears it."""

    def __init__(self, c: Check):
        super().__init__(daemon=True)
        self.c, self.heard, self.error, self.head = c, [], "", {}
        self.beats = 0

    def run(self):
        r = urllib.request.Request(self.c.address + "/api/v1/live", headers={"Authorization": "Bearer " + self.c.token, "User-Agent": "standards-qa", "Accept-Encoding": "gzip, br"})
        try:
            with OPEN.open(r, timeout=60) as a:
                self.head = a.headers
                kind = ""
                for line in a:
                    if line.startswith(b"event:"):
                        kind = line[6:].decode().strip()
                    elif line.startswith(b"data:"):
                        self.heard.append((time.monotonic(), f"{kind} {line[5:].decode().strip()}"))
                    elif line.startswith(b":"):
                        self.beats += 1
        except Exception as e:  # noqa: BLE001 (it is said below)
            self.error = str(e)

    def wait(self, pattern: str, seconds: float, since: float = 0) -> float | None:
        """How long after `since` such a name came, or nothing."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            for at, what in list(self.heard):
                if at >= since and re.search(pattern, what):
                    return at - since
            time.sleep(0.1)
        return None


def stream(c: Check, ear: Ear) -> None:
    """What stands between must neither hold the stream back, nor compress it, nor end it."""
    head = ear.head
    c.that("no-transform" in (head.get("Cache-Control") or ""), "the stream may not be compressed on its way", head.get("Cache-Control") or "")
    c.that(not head.get("Content-Encoding") and not head.get("Content-Length"), "nor is it", str(head.get("Content-Encoding")))
    c.that((head.get("Content-Type") or "").startswith("text/event-stream"), "it is a stream", head.get("Content-Type") or "")
    c.that(ear.is_alive(), "and it is still open", ear.error)


def github(c: Check, api: str, token: str, all_: dict) -> None:
    c.part("the same, as GitHub has it")

    def gh(path: str):
        r = urllib.request.Request(f"{api}/{path}", headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json", "User-Agent": "standards-qa"})
        try:
            with urllib.request.urlopen(r, timeout=60) as a:
                return json.load(a)
        except urllib.error.HTTPError as e:
            return None if e.code in (403, 404) else c.that(False, f"GitHub's {path}", str(e)) or None

    for r in all_["repos"]:
        pulls = gh(f"repos/{r['name']}/pulls?state=open&per_page=100")
        if pulls is None:
            print(f"  ({r['name']} is not this token's to read)")
            continue
        there = {p["number"]: p["head"]["sha"] for p in pulls}
        here = {p["number"]: p["commit"] for p in c.get("pulls") or [] if p["repo"] == r["name"]}
        c.that(there == here, f"{r['name']}: its open pull requests", f"GitHub {there}, here {here}")
        if r["pipeline"] == "none":
            continue
        runs = [x for x in (gh(f"repos/{r['name']}/actions/runs?per_page=30") or {}).get("workflow_runs", []) if x["path"].endswith("/ci.yml") and x["status"] == "completed"]
        known = {x["id"]: x for x in (c.get(f"runs?repo={r['name']}&most=400") or {"runs": []})["runs"]}
        for x in runs[:15]:
            mine = known.get(x["id"])
            if not mine:
                continue
            want = {"success": {"passed"}, "neutral": {"passed"}, "cancelled": {"cancelled", "failed", "standards"}}.get(x["conclusion"], {"failed", "standards"})
            c.that(mine["state"] in want and mine["attempt"] == x["run_attempt"], f"{r['name']}: run {x['id']}", f"GitHub {x['conclusion']}, attempt {x['run_attempt']}; here {mine['state']}, attempt {mine['attempt']}")
        latest = gh(f"repos/{r['name']}/releases/latest")
        if latest and r.get("release") and not r["release"].get("pre"):
            c.that(latest["tag_name"] == r["release"]["tag"], f"{r['name']}: its release", f"GitHub {latest['tag_name']}, here {r['release']['tag']}")


def press(c: Check, ear: Ear, repo: str) -> None:
    """A branch with a pull request of its own, and what the buttons do to it. All of it is taken away again."""
    c.part(f"what the buttons do, on a pull request made for it in {repo}")

    def gh(*args: str, data=None):
        done = subprocess.run(["gh", "api", *args], input=None if data is None else json.dumps(data), capture_output=True, text=True)
        return json.loads(done.stdout) if done.returncode == 0 and done.stdout.strip() else None

    branch = "qa-" + secrets.token_hex(4)
    default = gh(f"repos/{repo}")["default_branch"]
    with tempfile.TemporaryDirectory() as at:
        page = Path(at) / "docs" / f"qa-{branch[3:]}.md"
        me = ["git", "-C", at, "-c", "user.name=dashboard/qa.py", "-c", "user.email=qa@example.com", "-c", "core.hooksPath=/dev/null"]
        subprocess.run(["git", "clone", "-q", "--depth", "1", f"https://github.com/{repo}", at], check=True)
        page.parent.mkdir(exist_ok=True)
        page.write_text("# Made by dashboard/qa.py, and closed by it\n")
        subprocess.run([*me, "checkout", "-q", "-b", branch], check=True)
        subprocess.run([*me, "add", str(page)], check=True)
        subprocess.run([*me, "commit", "-q", "-m", "A page for the dashboard's check"], check=True)
        pushed = subprocess.run([*me, "push", "-q", "origin", branch], capture_output=True, text=True)
    if not c.that(pushed.returncode == 0, "a branch is made", pushed.stderr[-200:]):
        return
    number = 0
    try:
        began = time.monotonic()
        made = gh(f"repos/{repo}/pulls", "--input", "-", data={"title": "The dashboard's check (closed by itself)", "head": branch, "base": default, "body": "Made by `dashboard/qa.py`. It is never merged."})
        if not c.that(made, "a pull request is made"):
            return
        number = made["number"]
        at = f"pulls/{repo}/{number}"
        took = ear.wait(re.escape(f"pull:{repo}#{number}"), 60, began)
        c.that(took is not None and took < 20, "a new pull request is told at once", f"after {took} s")
        page = c.get(at) or {}
        c.that(page.get("pull", {}).get("title") == made["title"], "it has its page")
        c.that([f["filename"] for f in c.get(at + "/files") or []] == [f"docs/qa-{branch[3:]}.md"], "and its change")
        began = time.monotonic()
        subprocess.run(["gh", "api", f"repos/{repo}/issues/{number}/comments", "-f", "body=For the dashboard's check."], capture_output=True)
        took = ear.wait(re.escape(f"pull:{repo}#{number}"), 30, time.monotonic())
        c.that(took is not None, "a comment is told", "")
        print(f"  (a comment was here {time.monotonic() - began:.1f} s after it was sent to GitHub)")
        c.that(any("dashboard" in s["body"] and s["kind"] == "comment" for s in (c.get(at) or {}).get("talk", [])), "and is there when it is told")
        status, _, text = c.ask("POST", at + "/merge", {"commit": "0" * 40})
        c.that(status == 409 and "moved_on" in text, "a merge of another commit than the one shown is refused", f"{status} {text[:200]}")
        run = None
        for _ in range(30):
            run = (c.get(at) or {}).get("run")
            if run:
                break
            time.sleep(4)
        if c.that(run, "its CI shows"):
            status, _, text = c.ask("POST", f"runs/{repo}/{run['id']}/cancel")
            c.that(status == 200, "the run is cancelled", f"{status} {text[:200]}")
            for _ in range(40):
                now = c.get(f"runs/{repo}/{run['id']}") or {}
                if now.get("state") == "cancelled" or now.get("ended"):
                    break
                time.sleep(3)
            c.that(now.get("state") == "cancelled", "and is shown as cancelled", now.get("state", ""))
        for what, state in (("close", "closed"), ("reopen", "open"), ("close", "closed")):
            status, _, text = c.ask("POST", f"{at}/{what}")
            real = gh(f"repos/{repo}/pulls/{number}")["state"]
            c.that(status == 200 and json.loads(text)["state"] == state and real == ("open" if state == "open" else "closed"), f"{what}", f"{status} {text[:200]}; GitHub: {real}")
        past = c.get(f"pulls/past?repo={repo}&most=5") or {"pulls": []}
        c.that(any(p["number"] == number for p in past["pulls"]), "it is among the closed ones")
        status, _, text = c.ask("POST", at + "/delete-branch")
        c.that(status == 200 and gh(f"repos/{repo}/git/ref/heads/{branch}") is None, "its branch is deleted", f"{status} {text[:200]}")
        log = c.get("audit") or []
        c.that(any(str(number) in e["target"] and e.get("by") for e in log), "the log names this check")
    finally:
        if number:
            gh("-X", "PATCH", f"repos/{repo}/pulls/{number}", "-f", "state=closed")
        if gh(f"repos/{repo}/git/ref/heads/{branch}"):
            subprocess.run(["gh", "api", "-X", "DELETE", f"repos/{repo}/git/refs/heads/{branch}"], capture_output=True)
    settings = c.get("settings")
    if settings:
        was = settings["notify"]["minutes"]
        try:
            changed = {**settings, "notify": {**settings["notify"], "minutes": was + 1}}
            status, _, text = c.ask("PUT", "settings", changed)
            c.that(status == 200 and (c.get("settings") or settings)["notify"]["minutes"] == was + 1, "a setting is kept", text[:200])
        finally:
            c.ask("PUT", "settings", settings)
        c.that(c.get("settings") == settings, "and is as it was again")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("address")
    p.add_argument("--press", metavar="OWNER/NAME", help="try the buttons on a pull request made in this repository")
    p.add_argument("--token", default=os.environ.get("STANDARDS_TOKEN", ""), help="a token of Settings, API tokens; better in STANDARDS_TOKEN")
    p.add_argument("--minutes", type=float, default=0, help="listen to the stream for so long, and say what broke it")
    a = p.parse_args()
    if not a.token:
        p.error("it needs a token: make one in the dashboard under Settings, API tokens, and give it in STANDARDS_TOKEN")
    c = Check(a.address)
    api = json.loads((HERE / "openapi.json").read_text())
    status, _, text = c.ask("GET", "openapi.json", token="")
    if status == 200:
        c.that(json.loads(text) == api, "it runs what is in this checkout", "its description is another one")
        api = json.loads(text)
    stranger(c, api)
    demo(c)
    c.token = a.token
    if not c.that(c.ask("GET", "session")[0] == 200, "the token opens it"):
        return 1
    ear = Ear(c)
    ear.start()
    c.that(ear.wait("^ready ", 15) is not None, "the stream of events begins", ear.error)
    all_ = reads(c, api)
    if all(x is not None for x in all_.values()):
        rules(c, all_)
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if token:
            github(c, os.environ.get("GITHUB_API", "https://api.github.com"), token, all_)
    end = time.monotonic() + 40
    while time.monotonic() < end and not ear.beats:
        time.sleep(0.2)
    c.that(ear.beats > 0, "the stream lives", ear.error)
    stream(c, ear)
    if a.press:
        press(c, ear, a.press)
    if a.minutes:
        c.part(f"the stream, for {a.minutes:g} minutes")
        ear.join(a.minutes * 60)
        c.that(ear.is_alive(), "nothing between ends the stream", ear.error or "it was closed")
        print(f"  ({ear.beats} signs of life, {len(ear.heard) - 1} changes)")
    slow = sorted(c.slow, reverse=True)[:3]
    print(f"\n{c.good} things are as they should be, {len(c.bad)} are not. The slowest answers: " + ", ".join(f"{what} {took:.1f} s" for took, what in slow))
    return 1 if c.bad else 0


if __name__ == "__main__":
    sys.exit(main())
