"""GitHub's REST API, with the token of the run or the person's own `gh` sign-in."""

from __future__ import annotations

import io
import functools
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from . import app, standard

API = os.environ.get("GITHUB_API_URL", "https://api.github.com")
WEB = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
TRIES = 4


class Error(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(f"GitHub answered {status}: {message}" if status else f"GitHub could not be reached: {message}")
        self.status = status


class NoRemote(Error):
    def __init__(self):
        Exception.__init__(self, "this folder belongs to no repository of GitHub's: it has no remote named origin there")
        self.status = 404


def token() -> str:
    if mine := app.given():  # (the App's own word goes before a token: only a job that may do everything has its key)
        return mine
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        if os.environ.get(name):
            return os.environ[name]
    if theirs := _ghs():
        return theirs
    if said := standard.app():  # `standards setup` was run on this computer
        return app.token(said["id"], said["key"], said["owner"])
    raise Error(401, "not signed in: run `gh auth login`, or `standards setup`")


@functools.cache
def _ghs() -> str:
    """The token gh keeps, asked for once: on a Mac each time takes a second, and a command makes hundreds of requests."""
    if not shutil.which("gh"):
        return ""
    got = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True)
    return "" if got.returncode else got.stdout.strip()


class _Bare(urllib.request.HTTPRedirectHandler):
    """An artifact's address redirects to a store that refuses a request carrying GitHub's token."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new and urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
            new.headers.pop("Authorization", None)
            new.unredirected_hdrs.pop("Authorization", None)
        return new


_open = urllib.request.build_opener(_Bare).open


def call(method: str, path: str, body=None, raw: bool = False):
    """One request; an outage or a rate limit is waited out, a refusal is raised at once."""
    url = path if path.startswith("http") else f"{API}/{path.lstrip('/')}"
    data = json.dumps(body).encode() if body is not None else None
    for n in range(1, TRIES + 1):
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {token()}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "standards", **({"Content-Type": "application/json"} if data else {})})
        try:
            with _open(req, timeout=60) as r:
                got = r.read()
                return got if raw else json.loads(got) if got else {}
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace")
            try:
                message = json.loads(text).get("message", text)
            except ValueError:
                message = text[:200]
            wait = e.code >= 500 or e.code == 429 or (e.code == 403 and "rate limit" in message.lower())
            if not wait or n == TRIES:
                raise Error(e.code, message) from None
            time.sleep(min(60, int(e.headers.get("Retry-After") or 0) or 3 * n))
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if n == TRIES:
                raise Error(0, str(e)) from None
            time.sleep(3 * n)


def get(path: str, **query):
    return call("GET", path + ("?" + urllib.parse.urlencode(query) if query else ""))


def every(path: str, key: str | None = None, **query) -> list:
    """Every page of a list."""
    out, page = [], 1
    while True:
        got = get(path, per_page=100, page=page, **query)
        items = got[key] if key else got
        out += items
        if len(items) < 100:
            return out
        page += 1


def owned() -> list:
    """Every repository of the owner whose token or App this is."""
    return every("installation/repositories", "repositories") if app.given() else every("user/repos", affiliation="owner")


def hides(repos: list) -> None:
    """The runs of the standards repository can be read by everybody, and the names of private repositories are not
    theirs to read: GitHub puts stars where one would stand in the log, in a message of its own too."""
    if os.environ.get("GITHUB_ACTIONS"):
        for r in repos:
            if r["private"]:
                print(f"::add-mask::{r['full_name']}\n::add-mask::{r['name']}", flush=True)


def artifact(repo: str, ident: int) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(call("GET", f"repos/{repo}/actions/artifacts/{ident}/zip", raw=True))) as z:
        return {n: z.read(n) for n in z.namelist()}


def here(root) -> str:
    """owner/name of a checkout."""
    if os.environ.get("GITHUB_REPOSITORY"):
        return os.environ["GITHUB_REPOSITORY"]
    url = subprocess.run(["git", "remote", "get-url", "origin"], cwd=root, capture_output=True, text=True).stdout.strip()
    m = re.search(r"[:/]([^/:]+/[^/]+?)(\.git)?/?$", url)
    if not m:
        raise NoRemote()
    return m.group(1)


def marked(repo: str, mark: str) -> dict | None:
    """The open issue with this mark that a run wrote. Anybody may open one that looks like it in a public repository."""
    return next((i for i in every(f"repos/{repo}/issues", state="open")
                 if "pull_request" not in i and (i.get("body") or "").startswith(mark) and (i.get("user") or {}).get("type", "Bot") == "Bot"), None)


def upsert_issue(repo: str, mark: str, title: str, body: str | None) -> None:
    """The one open issue with this mark: made, changed in place, or closed when `body` is None."""
    mine = marked(repo, mark)
    if body is None:
        if mine:
            close_issue(repo, mine["number"], "It passes again.")
    elif mine:
        call("PATCH", f"repos/{repo}/issues/{mine['number']}", {"body": body})
    else:
        call("POST", f"repos/{repo}/issues", {"title": title, "body": body})


def close_issue(repo: str, number: int, why: str) -> None:
    call("POST", f"repos/{repo}/issues/{number}/comments", {"body": why})
    call("PATCH", f"repos/{repo}/issues/{number}", {"state": "closed"})


OURS = ("OWNER", "MEMBER", "COLLABORATOR")  # (a stranger may write what looks like one of ours)


def upsert_comment(repo: str, number: int, mark: str, body: str, bots: bool = True) -> None:
    """The one comment with this mark on a pull request: changed in place, made when there is none. Of two, which two
    machines made at the same moment, it is the newer: that is the one the dashboard reads."""
    mine = [c for c in every(f"repos/{repo}/issues/{number}/comments")
            if c["body"].startswith(mark) and (c.get("author_association", "OWNER") in OURS or (bots and c.get("user", {}).get("type") == "Bot"))]
    if mine:
        if mine[-1]["body"] != body:
            call("PATCH", f"repos/{repo}/issues/comments/{mine[-1]['id']}", {"body": body})
        return
    call("POST", f"repos/{repo}/issues/{number}/comments", {"body": body})
