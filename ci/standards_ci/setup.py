"""`standards setup`: standards in somebody's own GitHub account, from a terminal and nothing else (ARCHITECTURE.md
§ Setting it up). It makes the owner's App, their standards repository with the framework in it, and gives their
repositories the file that calls it. The dashboard, iPhone apps and what agents are told are a command each. Whatever
is there already is left as it is, so the same command goes on where it was cut off."""

from __future__ import annotations

import base64
import contextlib
import functools
import http.server
import io
import json
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path

from . import agents, app, github, own, seal, standard, talk, toml
from .talk import Stopped

PORTS = (8917, 8918, 8919)  # where the browser comes back to; GitHub is told of all three
PATIENCE = float(os.environ.get("STANDARDS_PATIENCE", 1800))
STEP = float(os.environ.get("STANDARDS_POLL", 2))
SETTINGS = own.SETTINGS
ID = re.compile(r"[A-Za-z0-9._-]{1,100}")


# ---- What this computer keeps -----------------------------------------------------------------------------


def keep(**more) -> dict:
    """Writes down what belongs together: which repository, which App, and what was changed. The App's key lies beside it."""
    said = {**standard.known(), **more}
    at = standard.folder()
    at.mkdir(parents=True, exist_ok=True)
    (at / "setup.json").write_text(json.dumps({k: v for k, v in said.items() if v is not None}, indent=1) + "\n")
    return said


def _pem() -> Path:
    return standard.folder() / "app.pem"


def signed_in() -> bool:
    """From here on this command speaks at GitHub as the owner's App."""
    said = standard.known().get("app")
    if not said or not _pem().is_file():
        return False
    os.environ["STANDARDS_APP_ID"], os.environ["STANDARDS_APP_KEY"] = str(said["id"]), _pem().read_text()
    os.environ["GITHUB_REPOSITORY_OWNER"] = said["owner"]
    return True


def changed(what: str, undo: dict | None = None) -> int:
    """A change goes into the list that `standards undo` reads."""
    said = standard.known().get("changes", [])
    n = max([c["n"] for c in said], default=0) + 1
    keep(changes=[*said[-199:], {"n": n, "at": datetime.now().isoformat(timespec="seconds"), "what": what, **({"undo": undo} if undo else {})}])
    return n


class Run:
    """What this run changed, for its end."""

    def __init__(self):
        self.where: dict[str, list[str]] = {}

    def add(self, where: str, what: str) -> None:
        self.where.setdefault(where, []).append(what)

    def says(self) -> None:
        n = sum(len(v) for v in self.where.values())
        if not n:
            return
        talk.title(f"What changed in this run ({n} change{'s' if n > 1 else ''})")
        for where, all_ in self.where.items():
            talk.say(f"  {where}")
            for what in all_:
                talk.say(talk.fold(f"    - {what}", "      "))


# ---- The App ----------------------------------------------------------------------------------------------


def manifest(owner_says: str, back: str) -> dict:
    """What GitHub's page is filled in with. Its events go to GitHub's own address until there is a dashboard: an App's
    webhook can be pointed elsewhere later, but not switched on."""
    return {"name": owner_says, "url": f"{github.WEB}/{standard.FRAMEWORK}", "public": False, "redirect_url": f"{back}/made",
            "callback_urls": [f"http://127.0.0.1:{p}/in" for p in PORTS], "request_oauth_on_install": True,
            "hook_attributes": {"url": "https://api.github.com/zen", "active": True}, "default_permissions": app.RIGHTS, "default_events": app.EVENTS}


class Browser:
    """The way through GitHub's pages and back: a page of this computer's own, for this command alone."""

    def __init__(self):
        self.state, self.got, self.came = secrets.token_urlsafe(16), {}, threading.Event()
        self.next = ""
        outer = self

        class Page(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                at = urllib.parse.urlsplit(self.path)
                q = dict(urllib.parse.parse_qsl(at.query))
                if at.path == "/":
                    return self.says(outer.form)
                if at.path not in ("/made", "/in") or "code" not in q or at.path == "/made" and q.get("state") != outer.state:
                    return self.says("<h1>This page is not from here</h1><p>Go back to the terminal.</p>", 404)
                outer.got[at.path] = q["code"]
                outer.came.set()
                if at.path == "/made":  # the terminal turns the code into the App, and says where it goes on
                    outer.on.wait(60)
                    if outer.next:
                        self.send_response(303)
                        self.send_header("Location", outer.next)
                        self.end_headers()
                        return None
                    return self.says("<h1>That did not work</h1><p>The terminal says why.</p>")
                return self.says("<h1>Done</h1><p>Go back to the terminal. This page can be closed.</p>")

            def says(self, body, status=200):
                page = ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>standards</title><style>body{font:17px/1.5 system-ui;'
                        'max-width:32em;margin:18vh auto;padding:0 24px;color-scheme:light dark}</style>' + body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)
        self.on, self.form = threading.Event(), ""
        for port in PORTS:
            try:
                self.server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Page)
                break
            except OSError:
                continue
        else:
            raise Stopped(f"The ports {', '.join(map(str, PORTS))} of this computer are all taken, and GitHub sends the browser back to one of them. Close what uses them.")
        self.at = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()

    def goes(self, to: str) -> None:
        with contextlib.suppress(Exception):
            if webbrowser.open(to):
                return
        talk.say(f"  Open this page: {to}")

    def waits(self, path: str, work: talk.Work, until: float) -> str:
        while path not in self.got:
            if time.monotonic() > until:
                raise Stopped("Nobody came back from GitHub. Run `standards setup` again: it goes on from here.")
            self.came.wait(0.3)
            self.came.clear()
        return self.got.pop(path)


def _form(action: str, said: dict) -> str:
    value = json.dumps(said).replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
    return (f'<h1>To GitHub…</h1><form id="f" method="post" action="{action}"><input type="hidden" name="manifest" value="{value}"><button>Go on</button></form>'
            '<script>document.getElementById("f").submit()</script>')


def the_app(run: Run, step: str) -> str:
    """The owner's App, made and installed. Answers a token of the owner's own, if the browser brought one: it makes the
    repository, which an App cannot, and is not kept."""
    said = standard.known().get("app")
    if said and _pem().is_file():
        try:
            at = app.installation(said["id"], _pem().read_text())
        except app.Wrong:
            at = said = None
            talk.say("· The App this computer knew is gone from GitHub: another is made.")
        if at:
            keep(app={**said, "owner": at["account"]["login"]})
            signed_in()
            talk.done(f"Your App is there: {said['name']}")
            return ""
    talk.say(f"{step} · Your GitHub App")
    talk.rows(Now="standards may do nothing in your account.",
              If_yes="your browser opens GitHub, with an App of your own filled in. You press Create, then Install. Nobody else has its key.",
              If_no="nothing changes, and setup ends here.", Undo="`standards remove`, or delete the App at GitHub.")
    if not talk.yes("Open GitHub?"):
        raise Stopped("Nothing was changed.")
    until = time.monotonic() + PATIENCE
    with Browser() as b, talk.Work("Waiting for you at GitHub…") as w:
        if not said:
            name = f"standards {secrets.token_hex(2)}"
            b.form = _form(f"{github.WEB}/settings/apps/new?state={b.state}", manifest(name, b.at))
            b.goes(b.at)
            code = b.waits("/made", w, until)
            made = app.ask("POST", f"app-manifests/{urllib.parse.quote(code)}/conversions")
            said = {"id": made["id"], "name": made["name"], "slug": made["slug"], "owner": made["owner"]["login"], "client": made["client_id"], "word": made["client_secret"]}
            keep(app=said)
            _pem().touch(mode=0o600)
            _pem().chmod(0o600)
            _pem().write_text(made["pem"])
            run.add("At GitHub", f"the App {made['name']}: made")
            run.add("This computer", f"{standard.folder()}: which App and repository are yours, and the App's key")
            w.say("it is made")
            b.next = f"{github.WEB}/apps/{made['slug']}/installations/new"
            b.on.set()
        else:
            b.goes(f"{github.WEB}/apps/{said['slug']}/installations/new")
        token = _comes_in(b, w, said, until)
        at = None
        while not at:
            at = app.installation(said["id"], _pem().read_text())
            if not at and time.monotonic() > until:
                raise Stopped("The App is not installed yet. Run `standards setup` again: it goes on from here.")
            if not at:
                time.sleep(STEP)
        w.say("it is installed")
    keep(app={**said, "owner": at["account"]["login"]})
    signed_in()
    talk.done(f"Your App is made: {said['name']}")
    n = github.get("installation/repositories", per_page=1)["total_count"]
    talk.done(f"Installed on your {n} repositor{'y' if n == 1 else 'ies'}")
    if at.get("repository_selection") != "all":
        talk.say(talk.fold(f"  ! It sees only the repositories you picked, and will not hear of new ones. *All repositories* is at {at.get('html_url', '')}", "    "))
    return token


def _comes_in(b: Browser, w: talk.Work, said: dict, until: float) -> str:
    code = b.waits("/in", w, until)
    body = urllib.parse.urlencode({"client_id": said["client"], "client_secret": said["word"], "code": code}).encode()
    with urllib.request.urlopen(urllib.request.Request(f"{github.WEB}/login/oauth/access_token", data=body, headers={"Accept": "application/json"}), timeout=30) as r:
        got = json.loads(r.read())
    if "access_token" not in got:
        raise Stopped(f"GitHub did not say who you are ({got.get('error_description') or got.get('error')}). Run `standards setup` again.")
    return got["access_token"]


def as_owner() -> str:
    """The owner's own word once more, for a run that goes on where another was cut off. GitHub asks nothing: it knows the App."""
    said = standard.known()["app"]
    with Browser() as b, talk.Work("Asking GitHub who you are, in your browser…") as w:
        b.goes(f"{github.WEB}/login/oauth/authorize?" + urllib.parse.urlencode({"client_id": said["client"], "redirect_uri": f"{b.at}/in"}))
        return _comes_in(b, w, said, time.monotonic() + PATIENCE)


# ---- The repository ---------------------------------------------------------------------------------------


def version(kit: Path = standard.KIT) -> tuple[str, str]:
    """Which commit of the framework this command came with, and its day."""
    try:
        said = json.loads((kit / "release.json").read_text())
        return said["commit"], said["version"]
    except (OSError, ValueError, KeyError):
        pass
    done = subprocess.run(["git", "log", "-1", "--format=%H %cs"], cwd=kit, capture_output=True, text=True)
    sha, _, day = done.stdout.strip().partition(" ")
    return sha, day.replace("-", ".")


RELEASED = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")
ASKED = 24 * 3600  # how often it is looked whether there is a newer version


def says_version() -> str:
    sha, number = version()
    return f"standards {number}" + (f" ({sha[:12]})" if sha else "")


def newest() -> str:
    """The number of the last release of the command, without a sign-in: GitHub leads from `latest` to its page."""
    with urllib.request.urlopen(urllib.request.Request(os.environ.get("STANDARDS_LATEST") or f"{github.WEB}/{standard.FRAMEWORK}/releases/latest", method="HEAD", headers={"User-Agent": "standards"}), timeout=10) as r:
        m = RELEASED.fullmatch(urllib.parse.unquote(r.geturl().rstrip("/").rpartition("/")[2]))
    return ".".join(m.groups()) if m else ""


def _newer(there: str, here: str) -> bool:
    a, b = RELEASED.fullmatch(there or ""), RELEASED.fullmatch(here or "")
    # (2026.12.30 is a day, which the command was called by before it had numbers: every number is newer)
    return bool(a) and (not b or int(b[1]) > 2000 or [*map(int, a.groups())] > [*map(int, b.groups())])


def hint() -> None:
    """Once a day, to a person at a terminal and after what they asked for: that there is a newer version. It is looked
    up beside them, so nothing ever waits for it."""
    try:
        if not (standard.KIT / "release.json").is_file() or not sys.stderr.isatty() or os.environ.get("CI") or sys.argv[1:2] == ["update"]:
            return
        kept = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "standards/newest.json"
        said = json.loads(kept.read_text()) if kept.is_file() else {}
        if time.time() - said.get("asked", 0) > ASKED:
            kept.parent.mkdir(parents=True, exist_ok=True)
            kept.write_text(json.dumps({**said, "asked": time.time()}))
            subprocess.Popen([sys.executable, "-c", LOOK, str(standard.KIT / "ci"), str(kept)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        here = version(standard.KIT)[1]
        if _newer(said.get("version", ""), here) and time.time() - said.get("told", 0) > ASKED:
            kept.write_text(json.dumps({**json.loads(kept.read_text()), "told": time.time()}))
            print(f"\nstandards {said['version']} is out, and this is {here}: `standards update`", file=sys.stderr)
    except (OSError, ValueError, TypeError):
        return  # it is a courtesy: nothing fails for it


LOOK = """import json, sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from standards_ci import setup
there, kept = setup.newest(), Path(sys.argv[2])
if there:
    kept.write_text(json.dumps({**json.loads(kept.read_text()), "version": there}))
"""


def _get(path: str):
    try:
        return github.get(path)
    except github.Error as e:
        if e.status in (404, 409):
            return None
        raise


def the_repository(run: Run, token: str, step: str) -> str:
    owner = standard.known()["app"]["owner"]
    name = standard.known().get("repository", "")
    if name and _get(f"repos/{name}"):
        talk.done(f"{name} is there")
    else:
        talk.say(f"\n{step} · Your standards repository")
        free = _get(f"repos/{owner}/{standard.NAME}") is None
        talk.rows(Now=f"the name {owner}/{standard.NAME} is {'free' if free else 'taken, by a repository of yours'}.",
                  Typed="a name for the repository your CI lives in: the framework and your settings. standards keeps the framework in it up to date by itself; the settings are yours.",
                  If_empty=f"it is called {standard.NAME}.", Undo="`standards remove` deletes it.")

        def good(said: str) -> str:
            if not ID.fullmatch(said):
                raise ValueError("Letters, digits, dots and dashes.")
            there = _get(f"repos/{owner}/{said}")
            if there and _get(f"repos/{owner}/{said}/contents/{own.ABOUT}") is None and _get(f"repos/{owner}/{said}/commits?per_page=1"):
                raise ValueError(f"{owner}/{said} is there and has other things in it. Another name.")
            if there and there["private"]:
                raise ValueError(f"{owner}/{said} is private, and GitHub lets a public repository use only public ones. Another name.")
            return f"{owner}/{said}"
        name = talk.until("Its name:", good, standard.NAME)
        if not _get(f"repos/{name}"):
            token = token or as_owner()
            with talk.Work(f"Making {name}…"):
                app.ask("POST", "user/repos", token, {"name": name.split("/")[1], "description": "CI for my repositories, and its settings", "has_wiki": False, "has_projects": False, "auto_init": True})
                _until(lambda: _get(f"repos/{name}/git/ref/heads/main"), "GitHub made the repository, and it cannot be reached yet. Run `standards setup` again.")
            talk.done(f"Made {name}. It is public, because GitHub lets a public repository use only public ones")
            run.add("At GitHub", f"{name}: made")
            changed(f"made {name}")
        keep(repository=name)
    if _get(f"repos/{name}/contents/{own.ABOUT}") is None:
        if standard.known().get("changes") and not run.where:
            talk.say("· Its framework is missing: copied now")
        with talk.Work("Copying the framework into it…"):
            day = copy(name, owner)
        talk.done(f"The framework is in it, version {day}")
    had = {s["name"] for s in github.get(f"repos/{name}/actions/secrets").get("secrets", [])}
    if not had >= {"STANDARDS_APP_ID", "STANDARDS_APP_KEY"}:
        secret(name, "STANDARDS_APP_ID", str(standard.known()["app"]["id"]))
        secret(name, "STANDARDS_APP_KEY", _pem().read_text())
        talk.done("Your App's key is in its secrets, where nobody can read it")
    return name


def _until(good, otherwise: str, tries: int = 20):
    for n in range(tries):
        if got := good():
            return got
        time.sleep(min(STEP, 0.5 * n))
    raise Stopped(otherwise)


def before(name: str) -> tuple[str, str]:
    """The standards of the owner's own that their repositories call until now, and its settings: from before there were
    copies, when both lay in one repository."""
    owner, seen = name.split("/")[0], {}
    for r in others(name):
        got = _get(f"repos/{r['full_name']}/contents/{FILES[0]}")
        if got and (m := standard.CALLS.search(base64.b64decode(got["content"]).decode())) and m[1] != name and m[1].split("/")[0] == owner:
            seen[m[1]] = seen.get(m[1], 0) + 1
    if not seen:
        return "", ""
    old = max(seen, key=seen.get)
    got = _get(f"repos/{old}/contents/{SETTINGS}")
    return old, base64.b64decode(got["content"]).decode() if got else ""


def copy(name: str, owner: str) -> str:
    """The framework this command came with, in one commit over GitHub's API, and the tag every repository calls."""
    sha, day = version()
    files = own.copied(name)
    files[own.ABOUT] = ("100644", own.about(standard.FRAMEWORK, sha, day, files))
    if _get(f"repos/{name}/contents/{SETTINGS}") is None:
        old, had = before(name)
        files[SETTINGS] = ("100644", re.sub(r"\A(#[^\n]*\n)*", own.first(owner).split("owner =")[0], had) if had else own.first(owner))
        if had:
            talk.say(f"· Your settings come from {old}, which your repositories call until now")
    head = github.get(f"repos/{name}/git/ref/heads/main")["object"]["sha"]
    tree = github.call("POST", f"repos/{name}/git/trees", {"base_tree": github.get(f"repos/{name}/git/commits/{head}")["tree"]["sha"],
                       "tree": [{"path": p, "mode": m, "type": "blob", "content": t} for p, (m, t) in files.items()]})["sha"]
    commit = github.call("POST", f"repos/{name}/git/commits", {"message": f"standards {day}\n\n{github.WEB}/{standard.FRAMEWORK}/commit/{sha}", "tree": tree, "parents": [head]})["sha"]
    github.call("PATCH", f"repos/{name}/git/refs/heads/main", {"sha": commit})
    if _get(f"repos/{name}/git/ref/tags/v2") is None:
        github.call("POST", f"repos/{name}/git/refs", {"ref": "refs/tags/v2", "sha": commit})
    return day


def secret(repo: str, name: str, value: str, environment: str = "") -> None:
    at = f"repos/{repo}/environments/{environment}/secrets" if environment else f"repos/{repo}/actions/secrets"
    key = github.get(f"{at}/public-key")
    github.call("PUT", f"{at}/{name}", {"encrypted_value": seal.seal(key["key"], value), "key_id": key["key_id"]})


def settings(name: str) -> tuple[str, str]:
    """The text of the owner's settings, and which version of the file that is."""
    got = github.get(f"repos/{name}/contents/{SETTINGS}")
    return base64.b64decode(got["content"]).decode(), got["sha"]


def write(name: str, change, what: str) -> tuple[str, str]:
    """Changes the owner's settings in one commit; `change` makes the new text of the old. Answers both."""
    for n in range(3):
        was, sha = settings(name)
        new = change(was)
        if new == was:
            return was, new
        try:
            github.call("PUT", f"repos/{name}/contents/{SETTINGS}", {"message": what, "content": base64.b64encode(new.encode()).decode(), "sha": sha, "branch": "main"})
            (standard.folder() / "fetched" / name / SETTINGS).unlink(missing_ok=True)
            return was, new
        except github.Error as e:
            if e.status != 409 or n == 2:  # (somebody else wrote it this moment)
                raise
    raise AssertionError


# ---- The repositories ------------------------------------------------------------------------------------


def others(name: str) -> list[dict]:
    """The owner's repositories that can call it."""
    owner = name.split("/")[0]
    return sorted((r for r in github.every("installation/repositories", "repositories") if r["owner"]["login"] == owner and not r["fork"] and not r["archived"]
                   and r["full_name"] != name and r["name"] not in ("standards-line", ".github")), key=lambda r: r["name"].lower())


def looks(repo: dict) -> str:
    """What is in a repository, in words: its languages, and how many suites standards would find."""
    from . import config, discover
    said = ", ".join(list(github.get(f"repos/{repo['full_name']}/languages"))[:2]) or "no code yet"
    if repo.get("size", 0) > 60_000 or repo.get("size", 1) == 0:  # (kB)
        return said
    try:
        with tempfile.TemporaryDirectory() as d:
            tarfile.open(fileobj=io.BytesIO(github.call("GET", f"repos/{repo['full_name']}/tarball/{repo['default_branch']}", raw=True))).extractall(d, filter="data")
            root = next(Path(d).iterdir())
            n = len(discover.suites(root, config.load(root)))
        return f"{said:<22} {n} suite{'' if n == 1 else 's'}"
    except Exception:  # (what cannot be read is no reason not to go on)
        return said


def the_repositories(run: Run, name: str, step: str) -> None:
    std = _mine(name)
    asked = "repositories" in tomllib.loads(settings(name)[0])
    all_ = others(name)
    if asked:
        took = _which(std, all_)
        talk.done(f"{len(took)} of your repositories call it" if took else "None of your repositories calls it yet")
        return
    if not all_:
        talk.say("\nYou have no other repository yet. A new one gets its CI by itself.")
        return
    found = []
    with talk.Work("Looking at your repositories…", len(all_)) as w:
        for i, r in enumerate(all_):
            w.say(r["name"], i)
            found.append(f"  {r['name']:<16} {looks(r)}")
    talk.done(f"Looked at {len(all_)} repositor{'y' if len(all_) == 1 else 'ies'}")
    talk.say("\n".join(found[:12] + ([f"  … and {len(found) - 12} more"] if len(found) > 12 else [])))
    talk.say(f"\n{step} · Your repositories")
    with talk.Work("Looking which CI they have now…", len(all_)) as w:
        there = _elsewhere(name, all_, w)
    if moving := [r["name"] for r in all_ if r["full_name"] in there]:
        talk.rows(Now=f"{len(moving)} of them call another standards already.",
                  Chosen="these call yours from now on. One that is left out loses the shared workflow file and its rule, and keeps its code and its tests.", Undo="`standards settings`.")
        took = which(name, all_, set(moving))
        if went := [r for r in all_ if r["name"] in moving and r not in took]:
            with talk.Work("Taking out what you left out…", len(went)) as w:
                for i, r in enumerate(went):
                    w.say(r["name"], i)
                    leave(r)
            talk.done(f"{', '.join(r['name'] for r in went)}: without standards now")
        if come := [r["name"] for r in took if r["name"] in moving]:
            move(run, name, all_, come)
        if new := [r for r in took if r["name"] not in moving]:
            hold(run, name, new)
        return
    talk.rows(Now="nothing was changed in any of them.",
              Chosen="each gets one small file, .github/workflows/ci.yml, by a pull request that merges by itself once its checks passed. After that a change reaches main only when its checks are green.",
              Undo="`standards remove <repository>`.")
    if took := which(name, all_, set()):
        hold(run, name, took)


def named(r: dict) -> str:
    return r["name"] + ("  (private)" if r["private"] else "")


def which(name: str, all_: list[dict], had: set[str]) -> list[dict]:
    """Which repositories are held to the standard: the owner says, and what they say is written into their settings."""
    talk.say("Which ones?")
    n = talk.pick("", [f"All {len(all_)}, and each new one", "All but some, and each new one", "Only some", "None yet"])
    if n == 1:
        talk.say("Which ones are left out?")
        off = talk.choose([named(r) for r in all_], set())
        took = [r for i, r in enumerate(all_) if i not in off]
    elif n == 2:
        on = talk.choose([named(r) for r in all_], {i for i, r in enumerate(all_) if r["name"] in had})
        took = [r for i, r in enumerate(all_) if i in on]
    else:
        took = all_ if n == 0 else []
    write(name, lambda t: _says_which(t, all_, took, n < 2), "Which repositories are held to the standard")
    return took


def _says_which(text: str, all_: list[dict], took: list[dict], new_ones: bool) -> str:
    """The settings with these repositories. `new_ones`: also each that is made from now on."""
    out = [standard.word(r) for r in all_ if r not in took] if new_ones else []
    return toml.put(toml.put(text, (), "leave_out", out or None), (), "repositories", "all" if new_ones else [standard.word(r) for r in took])


def _elsewhere(name: str, all_: list[dict], w: talk.Work | None = None) -> set[str]:
    out = set()
    for i, r in enumerate(all_):
        if w:
            w.say(r["name"], i)
        got = _get(f"repos/{r['full_name']}/contents/{FILES[0]}")
        if got and (m := standard.CALLS.search(base64.b64decode(got["content"]).decode())) and m[1] != name:
            out.add(r["full_name"])
    return out


def move(run: Run, name: str, all_: list[dict], moving: list[str]) -> None:
    """Repositories that call another standards already come over one after the other."""
    small = min((r for r in all_ if r["name"] in moving), key=lambda r: (r["private"], r.get("size", 0)))["name"]
    if len(moving) == 1:
        hold(run, name, [next(r for r in all_ if r["name"] == small)])
        return
    talk.say()
    talk.rows(Now=f"{len(moving)} of these call another standards.",
              Typed="which one comes over first, by a pull request that changes one line. Once its main is green here the others follow by themselves, within six hours.",
              If_empty=f"{small}, the smallest.", Undo="`standards remove <repository>`, or its file as it was.")

    def good(said: str) -> str:
        if said not in moving:
            raise ValueError(f"One of these: {', '.join(moving)}.")
        return said
    first = talk.until("Which one first:", good, small)

    write(name, lambda t: toml.put(t, ("move",), "first", first), f"{first} comes over first")
    hold(run, name, [next(r for r in all_ if r["name"] == first)])


def _which(std: dict, all_: list[dict]) -> list[dict]:
    return [r for r in all_ if standard.holds(std, r)]


def _mine(name: str) -> dict:
    return standard.over(tomllib.loads((standard.KIT / "defaults.toml").read_text()), tomllib.loads(settings(name)[0]))


def reconciler():
    sys.path.insert(0, str(standard.KIT / "reconcile"))
    import reconcile
    return reconcile


def hold(run: Run, name: str, took: list[dict]) -> None:
    """The reconciler, from here, on these repositories: what it says of each is kept, and what it did is counted."""
    rec = reconciler()
    rec.STANDARDS_REPO = name
    began, opened, straight, wrong = time.monotonic(), [], [], []
    with tempfile.TemporaryDirectory() as d:
        # (Its files are those of the owner's copy, which call that copy and not the framework.)
        for f in ("templates", "reconcile"):
            shutil.copytree(standard.KIT / f, Path(d) / f, ignore=shutil.ignore_patterns("__pycache__"))
        for p, (_, text) in own.copied(name).items():
            if p.startswith("templates/"):
                (Path(d) / p).write_text(text)
        shutil.copy(standard.KIT / "defaults.toml", d)
        (Path(d) / SETTINGS).write_text(settings(name)[0])
        (Path(d) / own.ABOUT).write_text("{}\n")
        was, rec.ROOT = rec.ROOT, Path(d)
        try:
            with talk.Work("Giving each its file…", len(took)) as w:
                for i, r in enumerate(took):
                    w.say(r["name"], i)
                    out = io.StringIO()
                    with contextlib.redirect_stdout(out):
                        bad = rec.main(["--apply", "--standard", str(Path(d) / SETTINGS), "--repo", r["name"]])
                    said = out.getvalue()
                    if "files: open pull request" in said or "files: update " in said:
                        opened.append(r["name"])
                    elif "start: on" in said:
                        straight.append(r["name"])
                    if bad:
                        wrong += [f"{r['name']}: {line.partition('::')[2].partition('::')[2] or line}" for line in said.splitlines() if line.startswith("::error")]
        finally:
            rec.ROOT = was
    took_ = talk.long(time.monotonic() - began)
    if opened:
        talk.done(f"{len(opened)} pull request{'s are' if len(opened) > 1 else ' is'} open. {'They merge by themselves' if len(opened) > 1 else 'It merges by itself'}. {took_}")
        run.add("At GitHub", f"a pull request in {'each of ' if len(opened) > 1 else ''}{len(opened)} repositor{'ies' if len(opened) > 1 else 'y'}")
    if straight:
        talk.done(f"{', '.join(straight)} had no CI: the file is on main already")
        run.add("At GitHub", f"the file that calls it: {', '.join(straight)}")
    for line in wrong:
        talk.say(talk.fold(f"  ! {line}", "    "))
    if not opened and not straight:
        talk.done("They have it already")
    for r in took:
        changed(f"{r['full_name']} calls {name}", {"remove": r["name"]})


MORE = """  The dashboard    see, merge and release from your phone
                   `standards setup dashboard`
  Your agents      teach Claude Code, Codex and opencode the loop
                   `standards setup agents`
  iPhone apps      your own, without the App Store
                   `standards setup iphone`, once there is a dashboard
  Your Mac         agents try things on its iPhones
                   in the dashboard, under Settings"""


def core() -> int:
    run = Run()
    talk.say(talk.fold("CI for all your repositories, set up in your GitHub account. Three questions, about five minutes. Nothing changes before you say yes, and `standards remove` takes all of it away again.") + "\n")
    token = the_app(run, "1 of 3")
    name = the_repository(run, token, "2 of 3")
    the_repositories(run, name, "3 of 3")
    run.says()
    talk.title("standards is set up. There is more, whenever you like:")
    talk.say(MORE)
    return 0


# ---- One repository more, or one less ----------------------------------------------------------------------


def ready() -> str:
    """The owner's repository, with the App at hand. Everything but the first setup needs both."""
    name = standard.known().get("repository", "")
    if not signed_in() or not name:
        raise Stopped("standards is not set up on this computer: `standards setup` does it, and goes on with what is there already.")
    return name


def _in_or_out(text: str, repo: dict, held: bool) -> str:
    """The settings with this one repository held to the standard, or not. What is said of the others and of new ones stays."""
    said, both = tomllib.loads(text), {repo["name"], f"id:{repo['id']}"}
    all_ = said.get("repositories", "all") == "all"
    if out := [x for x in said.get("leave_out", []) if x not in both] + ([standard.word(repo)] if all_ and not held else []):
        text = toml.put(text, (), "leave_out", out)
    else:
        text = toml.put(text, (), "leave_out", None)
    if not all_:
        text = toml.put(text, (), "repositories", [x for x in said["repositories"] if x not in both] + ([standard.word(repo)] if held else []))
    return text


def add(repo: str) -> int:
    name = ready()
    repo = repo.split("/")[-1]
    there = next((r for r in others(name) if r["name"].lower() == repo.lower()), None)
    if not there:
        raise Stopped(f"You have no repository {repo} that your App sees. (A fork or an archived one has no CI of its own.)")

    def change(t: str) -> str:
        return _in_or_out(t, there, True)
    write(name, change, f"{there['name']} is held to the standard")
    hold(Run(), name, [there])
    return 0


def take_out(repo: str) -> int:
    name = ready()
    all_ = others(name)
    there = next((r for r in all_ if r["name"].lower() == repo.split("/")[-1].lower()), None)
    if not there:
        raise Stopped(f"You have no repository {repo} that your App sees.")
    talk.title(f"Taking {there['name']} out")
    talk.rows(Now="its CI, its branch rule and its settings come from standards.",
              If_yes="a pull request takes the workflow file away, and the rule goes. Its code and its tests are not touched.",
              If_no="nothing changes.", Undo=f"`standards setup {there['name']}`.")
    if not talk.yes("Take it out?"):
        talk.say("Nothing was changed.")
        return 0

    def change(t: str) -> str:
        return _in_or_out(t, there, False)
    write(name, change, f"{there['name']} is no longer held to the standard")
    leave(there)
    n = changed(f"{there['full_name']} no longer calls {name}", {"add": there["name"]})
    talk.done(f"{there['name']} is out. A pull request takes its file away; undo: `standards undo {n}`")
    return 0


FILES = (".github/workflows/ci.yml", ".githooks/pre-push")


def leave(repo: dict) -> None:
    """The rule goes first: nothing would pass the check it asks for once the file is gone."""
    full, base = repo["full_name"], repo["default_branch"]
    std = tomllib.loads((standard.KIT / "defaults.toml").read_text())
    try:
        rules = _get(f"repos/{full}/rulesets") or []
    except github.Error as e:
        if e.status != 403:
            raise
        rules = []  # a private one on GitHub's free plan has none
    for r in rules:
        if r["name"] == std["ruleset"]["name"]:
            github.call("DELETE", f"repos/{full}/rulesets/{r['id']}")
    with contextlib.suppress(github.Error):
        for i in github.every(f"repos/{full}/issues", state="open"):
            if i["title"] == "Repository standards" and "pull_request" not in i:
                github.call("PATCH", f"repos/{full}/issues/{i['number']}", {"state": "closed", "state_reason": "not_planned"})
    for what in ("variables/STANDARD_CHECKLIST", "variables/STANDARD_SECRETS", *(f"secrets/{x}" for x in std["secrets"]["copy"])):
        with contextlib.suppress(github.Error):  # (it was not there)
            github.call("DELETE", f"repos/{full}/actions/{what}")
    here = [f for f in FILES if (got := _get(f"repos/{full}/contents/{f}?ref={base}")) and "Managed by " in base64.b64decode(got["content"]).decode()]
    if not here:
        return
    head = github.get(f"repos/{full}/git/ref/heads/{base}")["object"]["sha"]
    tree = github.call("POST", f"repos/{full}/git/trees", {"base_tree": github.get(f"repos/{full}/git/commits/{head}")["tree"]["sha"],
                       "tree": [{"path": f, "mode": "100644", "type": "blob", "sha": None} for f in here]})["sha"]
    commit = github.call("POST", f"repos/{full}/git/commits", {"message": "Without standards", "tree": tree, "parents": [head]})["sha"]
    branch = f"standard/without-{commit[:7]}"
    github.call("POST", f"repos/{full}/git/refs", {"ref": f"refs/heads/{branch}", "sha": commit})
    pull = github.call("POST", f"repos/{full}/pulls", {"title": "Without standards", "head": branch, "base": base, "body": "Asked for with `standards remove`. It takes away the file that calls the shared CI, and nothing else."})
    with contextlib.suppress(github.Error):  # (a rule of the owner's own may stand in the way: then they merge it)
        github.call("PUT", f"repos/{full}/pulls/{pull['number']}/merge", {"merge_method": "squash"})
        github.call("DELETE", f"repos/{full}/git/refs/heads/{branch}")
        # What still waits would run a file that is gone: a night, a merge. What runs already comes to its end.
        for r in github.every(f"repos/{full}/actions/workflows/ci.yml/runs", "workflow_runs", status="queued") if FILES[0] in here else ():
            with contextlib.suppress(github.Error):  # (it began meanwhile)
                github.call("POST", f"repos/{full}/actions/runs/{r['id']}/cancel")


def remove() -> int:
    name = ready()
    said = standard.known()
    took = [r for r in _which(_mine(name), others(name)) if _get(f"repos/{r['full_name']}/contents/{FILES[0]}")]
    talk.title("Taking standards out of your account")
    talk.rows(Now=f"{len(took)} repositor{'y calls' if len(took) == 1 else 'ies call'} {name}, and your App {said['app']['name']} does what it says.",
              If_yes=f"each of them loses its workflow file and its branch rule. {name} is deleted, with your settings. The App is taken out of your account.",
              If_no="nothing changes.", Undo="there is none. `standards setup` begins anew.")
    if talk.typed(f"Type {name} to do it:") != name:
        talk.say("Nothing was changed.")
        return 0
    with talk.Work("Taking each one out…", len(took)) as w:
        for i, r in enumerate(took):
            w.say(r["name"], i)
            leave(r)
    talk.done(f"{len(took)} repositories are without it")
    github.call("DELETE", f"repos/{name}")
    talk.done(f"{name} is deleted")
    pem = _pem().read_text()
    if at := app.installation(said["app"]["id"], pem):
        with contextlib.suppress(urllib.error.HTTPError):
            app.ask("DELETE", f"app/installations/{at['id']}", app.word(said["app"]["id"], pem))
    for f in ("setup.json", "app.pem"):
        (standard.folder() / f).unlink(missing_ok=True)
    shutil.rmtree(standard.folder() / "fetched", ignore_errors=True)
    talk.done("This computer has nothing of it any more, but the command itself")
    talk.title("At GitHub: delete the App")
    talk.say(f"  1. Open {github.WEB}/settings/apps/{said['app']['slug']}/advanced\n  2. Press *Delete GitHub App*. GitHub lets only you do that.")
    return 0


# ---- The dashboard ----------------------------------------------------------------------------------------


def address(said: str) -> str:
    said = said.strip().rstrip("/")
    said = said if "://" in said else f"https://{said}"
    at = urllib.parse.urlsplit(said)
    if at.scheme != "https" or not at.hostname or at.path or "." not in at.hostname:
        raise ValueError("A name alone, such as ci.example.com. GitHub calls it over https.")
    return f"https://{at.netloc}"


def answers(at: str) -> tuple[dict | None, str]:
    """What the dashboard says it is; or what is wrong on the way there, in words."""
    host = urllib.parse.urlsplit(at).hostname
    try:
        socket.getaddrinfo(host, 443)
    except OSError:
        return None, "the name leads nowhere yet"
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{at}/api/v1/instance", headers={"User-Agent": "standards"}), timeout=8) as r:
            return json.loads(r.read()), ""
    except urllib.error.HTTPError as e:
        return None, f"something else answers there ({e.code}): the name has to lead to port 8080 of the dashboard" if e.code not in (502, 503, 504) else "the name is there, and nothing answers behind it"
    except (ssl.SSLError, urllib.error.URLError) as e:
        if isinstance(getattr(e, "reason", e), ssl.SSLError):
            return None, "the name is there, and its certificate is not ready"
        return None, "the name is there, and nothing answers behind it"
    except ValueError:
        return None, "a sign-in or another page answers there: `/api` and `/hooks` have to be open"
    except OSError:
        return None, "the name is there, and nothing answers behind it"


COMPOSE = "dashboard/compose.yml"


def dashboard() -> int:
    name, run = ready(), Run()
    std = _mine(name)
    talk.say(talk.fold("Your own page for everything after a push. It runs on a server of yours that GitHub can reach: one small container, with one folder of data."))
    at = std.get("dashboard", {}).get("address", "")
    if not at:
        talk.say("\n1 of 2 · Its address")
        talk.rows(Typed="a name for it alone, in a domain of yours, such as ci.example.com. GitHub and your phone reach it there.", If_empty="it is asked again.")
        at = talk.until("Its address:", address)
    is_, _ = answers(at)
    if is_ and is_.get("configured"):
        talk.done(f"There is a dashboard at {at}")
        hand_over(at)
        first = ""
    else:
        first = _files(at, run)
        is_ = _comes_up(at)
        talk.done(f"The dashboard answers, version {is_.get('version', '')}")
        talk.done("It has your App. There was no key to copy")
    _, new = write(name, lambda t: toml.put(t, ("dashboard",), "address", at), "Where the dashboard is")
    secret(name, "STANDARDS_DASHBOARD", at)
    took = _heard(at)
    if took is None:
        talk.say(talk.fold(f"  ! GitHub's events do not reach {at}/hooks/github yet. The usual reason is a sign-in in front of it: let `/hooks` through, it checks GitHub's signature itself. The dashboard's Settings say when they come.", "    "))
    else:
        talk.done(f"GitHub's events reach it, after {took:.1f} s")
    run.add("At GitHub", f"{name}: the dashboard's address in your settings")
    changed(f"the dashboard is at {at}")
    if first:
        talk.say(f"\nOpen {at} and choose your passcode.\nThis link lets you do it, once: {at}/first/{first}")
    run.says()
    return 0


def _files(at: str, run: Run) -> str:
    talk.say("\n2 of 2 · Where its files go")
    talk.rows(Now="two files, for you to take to your server.", If_empty="./standards-dashboard, in this folder.")
    folder = Path(talk.typed("The folder:") or "standards-dashboard").expanduser()
    folder.mkdir(parents=True, exist_ok=True)
    env = folder / ".env"
    was = dict(re.findall(r"^(\w+)='?(.*?)'?$", env.read_text(), re.M)) if env.is_file() else {}
    first = was.get("SETUP_KEY") or f"{secrets.token_hex(2)}-{secrets.token_hex(2)}".upper()
    said = standard.known()["app"]
    env.touch(mode=0o600)
    env.chmod(0o600)
    key = _pem().read_text().strip().replace("\n", "\\n")
    env.write_text("# What the dashboard is told when it starts. GITHUB_APP_KEY is your App's key: show this file to nobody.\n"
                   f"ADDRESS={at}\nSETUP_KEY={first}\nGITHUB_APP_ID={said['id']}\nGITHUB_APP_KEY='{key}'\n")
    (folder / "compose.yml").write_text((standard.KIT / COMPOSE).read_text())
    talk.done(f"Wrote compose.yml and .env into {folder}")
    run.add("This computer", f"{folder}: compose.yml and .env")
    talk.title("On your server: start it")
    talk.say(talk.fold("  1. Take the two files there, by any way you like. Dokploy, Coolify and Portainer take compose.yml as it is.", "     "))
    talk.say(f"  2. In their folder: `docker compose up -d`\n  3. Let {at} lead to port 8080 of that server.")
    talk.rows(Then="it is seen here, and this goes on by itself.", If_not="what is wrong is said here: no DNS, no HTTPS, or no answer.")
    return first


def _comes_up(at: str) -> dict:
    until = time.monotonic() + PATIENCE
    with talk.Work(f"Waiting for {at}…") as w:
        while True:
            is_, why = answers(at)
            if is_:
                return is_
            w.say(why)
            if time.monotonic() > until:
                raise Stopped(f"{at} does not answer: {why}. The files stay as they are; run `standards setup dashboard` again once it runs.")
            time.sleep(STEP)


def _heard(at: str) -> float | None:
    """How long GitHub took to bring the dashboard an event: the last of its App's deliveries says so."""
    said = standard.known()["app"]
    pem = _pem().read_text()
    for _ in range(15):
        try:
            for d in app.ask("GET", "app/hook/deliveries?per_page=5", app.word(said["id"], pem)):
                if d["status_code"] in (200, 202) and d.get("url", at).startswith(at):
                    return float(d["duration"])
        except (OSError, KeyError, ValueError):
            pass
        time.sleep(STEP)
    return None


def hand_over(at: str) -> None:
    """A dashboard that is there gets the App from here, once its owner, signed in there, said that this terminal may."""
    said, word = standard.known()["app"], secrets.token_urlsafe(32)

    def tell(what: str, body: dict):
        with urllib.request.urlopen(urllib.request.Request(f"{at}/hooks/setup/{what}", data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "User-Agent": "standards"}), timeout=60) as r:
            return r.status, json.loads(r.read() or b"{}")
    try:
        _, asked = tell("ask", {"word": word, "app": said["name"], "from": socket.gethostname().removesuffix(".local")})
    except urllib.error.HTTPError as e:
        raise Stopped(f"The dashboard at {at} does not take an App from here ({e.code}): it may be an older one. It updates itself; try again later.") from None
    if asked.get("has"):
        talk.done("It has your App already")
        return
    link = f"{at}/let/{asked['code']}"
    talk.say(f"\nOpen {link} and press *Let it*: the dashboard gets your App {said['name']} from this terminal, and leaves the one it has now.")
    with contextlib.suppress(Exception):
        webbrowser.open(link)
    until = time.monotonic() + PATIENCE
    with talk.Work("Waiting for you there…"):
        while time.monotonic() < until:
            try:
                status, _ = tell("give", {"word": word, "id": said["id"], "key": _pem().read_text()})
                if status == 200:
                    break
            except urllib.error.HTTPError as e:
                raise Stopped("The dashboard was told no. Nothing changed there." if e.code == 403 else f"The dashboard did not take the App: {e.read().decode(errors='replace')[:300]}") from None
            time.sleep(STEP)
        else:
            raise Stopped("Nobody pressed it. Run `standards setup dashboard` again.")
    talk.done("It has your App now")


# ---- How everything stands -------------------------------------------------------------------------------


def overview() -> int:
    """`standards` alone."""
    said = standard.known()
    day = version()[1]
    if not signed_in() or "repository" not in said:
        repo = standard.repository()
        talk.say(f"standards {day}" + (f"    {repo}" if repo else ""))
        talk.say("\n  " + (f"This repository's CI is {repo}'s. `standards check` before a push, `standards wait` after it, `standards --help` for the rest." if repo else
                          "Not set up yet: `standards setup` does it. `standards --help` says what else there is."))
        return 0
    name = said["repository"]
    talk.say(f"standards {day}{name:>{max(2, talk.wide() - 10 - len(day))}}\n")

    def line(mark: str, what: str, text: str, fix: str = "") -> None:
        talk.say(talk.fold(f"  {mark} {what:<15} {text}", " " * 20))
        if fix:
            talk.say(" " * 20 + fix)
    std = _mine(name)
    took = _which(std, others(name))
    about = json.loads(base64.b64decode(github.get(f"repos/{name}/contents/{own.ABOUT}")["content"]))
    missing = [r["name"] for r in took if not (got := _get(f"repos/{r['full_name']}/contents/{FILES[0]}")) or f"{name}/" not in base64.b64decode(got["content"]).decode()]
    coming = [n for n in missing if any(p["head"]["ref"] == "standard/files" for p in github.get(f"repos/{name.split('/')[0]}/{n}/pulls", state="open"))]
    missing = [n for n in missing if n not in coming]
    if coming and not missing:
        line("·", "Repositories", f"{len(took)}. In {', '.join(coming[:4])}{' and more' if len(coming) > 4 else ''} the pull request that brings it is still open")
    elif missing:
        line("!", "Repositories", f"{len(took)}, and {', '.join(missing[:4])}{' and more' if len(missing) > 4 else ''} do{'es' if len(missing) == 1 else ''} not call it yet", f"fix: `standards setup {missing[0]}`")
    else:
        line("✓", "Repositories", f"{len(took)}, all on version {about['version']}")
    line("✓", "Your App", said["app"]["name"])
    if at := std.get("dashboard", {}).get("address"):
        began = time.monotonic()
        is_, why = answers(at)
        line(*(("✓", "The dashboard", f"{at}, answers in {round((time.monotonic() - began) * 1000)} ms") if is_ else ("!", "The dashboard", f"{at}: {why}")))
    else:
        line("·", "The dashboard", "none yet", "`standards setup dashboard`")
    try:
        ends = github.get(f"repos/{name}/actions/variables/APPLE_MEMBERSHIP")["value"]
        line("✓", "iPhone apps", f"set up. Apple's membership until {ends}")
    except github.Error:
        line("·", "iPhone apps", "not set up", "`standards setup iphone`")
    gaps = agents.missing(Path.home())
    line("!", "Your agents", "; ".join(gaps), "fix: `standards setup agents`") if gaps else line("✓", "Your agents", "know how it works")
    if at:
        line("·", "Your Mac", f"connected or not, it is at {at}/mac")
    return 0


# ---- The settings, with questions -------------------------------------------------------------------------


def _change(name: str, change, what: str) -> None:
    """One setting, written and with its way back."""
    with talk.Work("Writing it…"):
        was, new = write(name, change, what)
    if was == new:
        talk.say("It is like that already.")
        return
    n = changed(what, {"settings": was, "after": new})
    talk.done(f"Changed in {name}: {what}; undo: `standards undo {n}`")


def choices() -> int:
    """`standards settings`."""
    name = ready()
    talk.say(f"Your settings, in {name}")
    while True:
        std = _mine(name)
        owned = others(name)
        odd = {r: v for r, v in std.get("repos", {}).items() if r != ".github" and v}
        words = {r: ", ".join(["no nightly run" if x == "nightly" else f"no {x}" for x in v.get("skip", [])] + ([f"{len(v['audit_exempt'])} files it need not have"] if v.get("audit_exempt") else []) + (["merged otherwise"] if v.get("leave") else [])) for r, v in odd.items()}
        write_ = std.get("people", {}).get("may_write", [])
        took = _which(std, owned)
        n = talk.pick("", [f"Updates            {'by themselves' if std['updates']['when'] == 'by itself' else 'when you say so'}",
                           f"Repositories       {'all ' if len(took) == len(owned) else ''}{len(took)}{'' if len(took) == len(owned) else f' of {len(owned)}'}",
                           f"Who may write      you, and your App{''.join(f', {w}' for w in write_)}",
                           f"Nightly runs       in {'every one' if not (out := [r for r, v in odd.items() if {'nightly', 'night'} & set(v.get('skip', []))]) else 'every one but ' + ', '.join(out)}",
                           f"Exceptions         {'; '.join(f'{r}: {w}' for r, w in words.items() if w) or 'none'}",
                           "Done"], 5)
        if n == 5:
            return 0
        talk.say()
        if n == 0:
            by_itself = std["updates"]["when"] == "by itself"
            talk.say("New versions of standards")
            talk.rows(Now="each comes into your repository by itself, is tried on all of yours, and only then do they use it." if by_itself else "one that is out waits until you say so, here or in the dashboard.",
                      If_yes="from now on one waits until you say so." if by_itself else "from now on they come by themselves.", If_no="it stays as it is.", Undo="here again.")
            if talk.yes("Be asked first?" if by_itself else "Let them come?"):
                _change(name, lambda t: toml.put(t, ("updates",), "when", "when I say so" if by_itself else "by itself"), "new versions " + ("wait for a word of yours" if by_itself else "come by themselves"))
        elif n == 1:
            talk.say("Which repositories are held to the standard")
            on = talk.choose([named(r) for r in owned], {i for i, r in enumerate(owned) if r in took})
            new = [r for i, r in enumerate(owned) if i in on]
            went, came = [r for r in took if r not in new], [r for r in new if r not in took]
            if went or came:
                _change(name, lambda t: functools.reduce(lambda t, r: _in_or_out(t, r, r in came), [*went, *came], t),
                        "; ".join(x for x in (", ".join(r["name"] for r in came) and f"in: {', '.join(r['name'] for r in came)}", ", ".join(r["name"] for r in went) and f"out: {', '.join(r['name'] for r in went)}") if x))
                for r in went:
                    leave(r)
                if came:
                    hold(Run(), name, came)
        elif n == 2:
            talk.say("Who may open, close and merge pull requests")
            talk.rows(Now=f"you and your App{''.join(f', and {w}' for w in write_)}. Anybody else who can write is told to you.", Typed="the names at GitHub of everybody else who may, with a space between them.", If_empty="nobody else.", Undo="here again.")

            def names(said: str) -> list[str]:
                got = said.split()
                if bad := [x for x in got if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}(\[bot\])?", x)]:
                    raise ValueError(f"{bad[0]} is no name at GitHub.")
                return got
            got = talk.until("Their names:", names)
            _change(name, lambda t: toml.put(t, ("people",), "may_write", got), f"who else may write: {', '.join(got) or 'nobody'}")
        elif n == 3:
            i = talk.pick("Which one?", [f"{r['name']:<18} {'no nightly run' if {'nightly', 'night'} & set(odd.get(r['name'], {}).get('skip', [])) else 'every night'}" for r in took])
            r = took[i]
            skip = [x for x in odd.get(r["name"], {}).get("skip", []) if x not in ("nightly", "night")]
            off = len(skip) != len(odd.get(r["name"], {}).get("skip", []))
            talk.say(f"\n{r['name']} has {'no' if off else 'a'} nightly run")
            talk.rows(Now=("nobody looks at night whether it still works." if off else "every night all of its tests run, the long ones too.") + (" It is private, so a night takes some of your free minutes." if r["private"] else ""),
                      If_yes="its nightly run is back, from tonight on." if off else "there is none from tonight on.", If_no="it stays as it is.", Undo="here again.")
            if talk.yes("Bring it back?" if off else "Leave it out?"):
                new_ = skip if off else [*skip, "nightly"]
                _change(name, lambda t: toml.put(t, ("repos", r["name"]), "skip", new_ or None), f"{r['name']} has {'a nightly run again' if off else 'no nightly run'}")
        else:
            talk.say(talk.fold(f"Exceptions beside the night are rare and need a reason, so they are written into the file with one: {github.WEB}/{name}/edit/main/{SETTINGS}. What each can be is in defaults.toml beside it."))
        talk.say()


def undo(n: int) -> int:
    name = ready()
    c = next((c for c in standard.known().get("changes", []) if c["n"] == n), None)
    if not c or "undo" not in c:
        raise Stopped(f"There is no change {n} that can be taken back." if not c else f"Change {n}, {c['what']}, is not taken back like this: `standards remove` takes all of it away.")
    how = c["undo"]
    if "add" in how:
        return add(how["add"])
    if "remove" in how:
        return take_out(how["remove"])
    now, _ = settings(name)
    if now != how["after"]:
        # (Something was changed since: only what this one changed goes back.)
        was, after = tomllib.loads(how["settings"]), tomllib.loads(how["after"])
        text = now
        for table, key in _differ(was, after):
            value = was
            for k in (*table, key):
                value = value.get(k) if isinstance(value, dict) else None
            text = toml.put(text, table, key, value)
    else:
        text = how["settings"]
    _change(name, lambda _: text, f"as before change {n} ({c['what']})")
    return 0


def _differ(a: dict, b: dict, at: tuple[str, ...] = ()) -> list[tuple[tuple[str, ...], str]]:
    out = []
    for k in sorted({*a, *b}):
        x, y = a.get(k), b.get(k)
        if isinstance(x, dict) or isinstance(y, dict):
            out += _differ(x or {}, y or {}, (*at, k))
        elif x != y:
            out.append((at, k))
    return out


def _command(to: str) -> int:
    """This command, as the installer put it here: the newest release, or the one that was asked for."""
    here = version()[1]
    if to and not RELEASED.fullmatch(to):
        raise Stopped(f"{to} is no version such as 2.1.0. {github.WEB}/{standard.FRAMEWORK}/releases has them all.")
    to = to.removeprefix("v")
    try:
        there = to or newest()
    except OSError as e:
        raise Stopped(f"GitHub did not say which version is the newest: {getattr(e, 'reason', e)}. Is this computer online?") from None
    if there and there == here:
        talk.done(f"standards {here} is here already" if to else f"standards {here} is the newest version")
        return 0
    if done := subprocess.run(["sh", str(standard.KIT / "install.sh")], env={**os.environ, "STANDARDS_UPDATES": here, **({"STANDARDS_VERSION": f"v{to}"} if to else {})}).returncode:
        return done
    if there:
        talk.say(f"What is new: {github.WEB}/{standard.FRAMEWORK}/releases/tag/v{there}")
    return 0


def update(to: str = "") -> int:
    """`standards update [VERSION]`: this command, and the version the owner's repositories call."""
    done = _command(to) if (standard.KIT / "release.json").is_file() else None
    if done or to:
        if done is None:
            raise Stopped("This command came with your agents' rules, and has the version your repositories call.")
        return done
    if signed_in() and (name := standard.known().get("repository")):
        github.call("POST", f"repos/{name}/actions/workflows/update.yml/dispatches", {"ref": "main", "inputs": {"now": "true"}})
        talk.done(f"{name} looks for a new version now, and tries it on your repositories before they use it")
    elif done is None:
        talk.say("This command came with your agents' rules and is updated with them.")
    return 0


def iphone(again: bool) -> int:
    from . import phones
    name = ready()
    std = _mine(name)
    if not std.get("dashboard", {}).get("address"):
        raise Stopped("There is no dashboard yet, from which they are installed: `standards setup dashboard` starts one.")
    if not std["iphone"]["prefix"]:
        host = urllib.parse.urlsplit(std["dashboard"]["address"]).hostname.split(".")
        given, domain = ".".join(reversed(host[-2:])), ".".join(host[-2:])
        talk.say("What your apps are called at Apple")
        talk.rows(Typed=f"what every name begins with: your domain the other way round. An app Notes is then {given}.notes. It can never change.", If_empty=given, Undo="there is none once an app was signed.")

        def good(said: str) -> str:
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*(\.[A-Za-z0-9-]+)+", said):
                raise ValueError("Two words or more with dots between them, such as com.example.")
            return said
        prefix = talk.until("It begins with:", good, given)
        write(name, lambda t: toml.put(toml.put(t, ("iphone",), "prefix", prefix), ("iphone",), "domain", domain), "What iPhone apps are called at Apple")
        talk.done(f"Their names begin with {prefix}")
    return phones.setup(again)


def told_agents() -> int:
    talk.say(talk.fold("What your coding agents are told: how to test here, how to wait for CI, and how to try things on machines. Beside your own instructions, which stay as they are."))
    talk.rows(Now="; ".join(agents.missing(Path.home())) or "they know it; what changed since is brought up to date.",
              If_yes="the rules, the skills and the hooks are added for Claude Code, and for Codex and opencode where they are here.",
              If_no="nothing changes.", Undo="`standards remove agents`.")
    if not talk.yes("Tell them?"):
        talk.say("Nothing was changed.")
        return 0
    for line in agents.setup(Path.home()) or ["Everything was there already"]:
        talk.done(line)
    return 0


def main(what: str, again: bool = False) -> int:
    """`standards setup [WHAT]`."""
    def work() -> int:
        if what == "":
            return core()
        if what == "dashboard":
            return dashboard()
        if what == "agents":
            return told_agents()
        if what == "iphone":
            return iphone(again)
        return add(what)
    return guarded(work, f"standards setup{f' {what}' if what else ''}")


def guarded(work, name: str) -> int:
    """Whatever goes wrong is said to a person, with what to do about it."""
    try:
        with talk.Beat():
            return work()
    except Stopped as e:
        talk.say(talk.fold(str(e)))
        return 1
    except (github.Error, urllib.error.URLError, app.Wrong, TimeoutError, ConnectionError) as e:
        talk.say(talk.fold(f"✕ {e}. Nothing is half done.", "  "))
        talk.say(f"  Run `{name}` again: it goes on from here.")
        return 1
    except KeyboardInterrupt:
        talk.say(f"\nStopped. What was done stays, and `{name}` goes on from here.")
        return 130
