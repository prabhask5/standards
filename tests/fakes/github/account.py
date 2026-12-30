"""An account at GitHub, as far as `standards setup` uses one: the App's pages, repositories with real commits' trees,
secrets that only their own key opens, pull requests and rules. Everything is kept in memory and can be looked at."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import tarfile
import threading
import urllib.parse
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = ""  # an RSA key, made once by whoever uses this


def sha(*parts) -> str:
    return hashlib.sha1(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


class Repo:
    def __init__(self, name: str, private=False, files: dict[str, str] | None = None):
        self.name, self.private = name, private
        self.trees: dict[str, dict[str, str]] = {}
        self.commits: dict[str, dict] = {}
        self.refs: dict[str, str] = {}
        self.secrets: dict[str, dict] = {}
        self.variables: dict[str, str] = {}
        self.rulesets: list[dict] = []
        self.pulls: list[dict] = []
        self.set: dict = {}
        self.modes: dict[str, str] = {}
        self.runs: list[dict] = []
        self.started: list[tuple[str, dict]] = []
        if files is not None:
            self.commit(files, [], "first", "heads/main")

    def tree(self, files: dict) -> str:
        t = sha("tree", files)
        self.trees[t] = dict(files)
        return t

    def commit(self, files, parents, message, ref="") -> str:
        t = files if isinstance(files, str) else self.tree(files)
        c = sha("commit", t, parents, message, len(self.commits))
        self.commits[c] = {"tree": t, "parents": parents, "message": message}
        if ref:
            self.refs[ref] = c
        return c

    def files(self, ref="heads/main") -> dict[str, str]:
        at = self.refs.get(ref) or self.refs.get(f"heads/{ref}") or self.refs.get(f"tags/{ref}") or ref
        return self.trees[self.commits[at]["tree"]] if at in self.commits else {}


class Account:
    """`alex`, with some repositories, a browser that presses what it is shown, and an App once one was made."""

    def __init__(self, login="alex", key=""):
        self.login, self.key = login, key
        self.repos: dict[str, Repo] = {}
        self.app: dict | None = None
        self.installed = False
        self.sees_all = True
        self.asked: list[str] = []
        self.gone: set[str] = set()
        self.breaks = ""  # the next request of this kind gets no answer
        self.seen: set[str] = set()  # names and values that must never show up
        account = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def handle_any(self):
                size = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(size)
                line = f"{self.command} {self.path.split('?')[0]}"
                account.asked.append(line)
                if account.breaks and re.search(account.breaks, line):
                    account.breaks = ""
                    self.close_connection = True
                    self.connection.close()
                    return
                at = urllib.parse.urlsplit(self.path)
                status, said = account.answer(self.command, urllib.parse.unquote(at.path).strip("/"), dict(urllib.parse.parse_qsl(at.query)), body, self.headers)
                if isinstance(said, str) and status == 303:
                    self.send_response(303)
                    self.send_header("Location", said)
                    self.end_headers()
                    return
                raw = said if isinstance(said, bytes) else b"" if said is None else json.dumps(said).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = handle_any
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    @staticmethod
    def number(name: str) -> int:
        return 100 + zlib.crc32(name.encode()) % 100_000

    def about(self, r: Repo) -> dict:
        return {"id": self.number(r.name), "name": r.name, "full_name": f"{self.login}/{r.name}", "private": r.private, "fork": False, "archived": False, "default_branch": "main", "size": 0 if not r.refs else 40,
                "owner": {"login": self.login, "type": "User"}, "html_url": f"https://github.com/{self.login}/{r.name}", "permissions": {"admin": True}, **r.set}

    def answer(self, how: str, path: str, q: dict, body: bytes, headers):
        try:
            said = json.loads(body or b"{}")
        except ValueError:
            said = dict(urllib.parse.parse_qsl(body.decode()))
        who = (headers.get("Authorization") or "").removeprefix("Bearer ")
        no = (404, {"message": "Not Found"})
        # What a browser and the App's own word reach.
        if path == "login/oauth/access_token":
            return 200, {"access_token": "ghu_FAKEowner"} if said.get("client_secret") == "FAKE-client" else {"error": "bad_verification_code"}
        if m := re.fullmatch(r"app-manifests/(.+)/conversions", path):
            return 201, {"id": 77, "name": self.app["name"], "slug": self.app["name"].replace(" ", "-"), "owner": {"login": self.login}, "client_id": "Iv1", "client_secret": "FAKE-client", "pem": self.key, "webhook_secret": "w"}
        if path == "app/installations":
            return 200, [{"id": 5, "account": {"login": self.login}, "repository_selection": "all" if self.sees_all else "selected", "html_url": "https://github.com/settings/installations/5"}] if self.installed else []
        if path == "app/installations/5/access_tokens":
            return 201, {"token": "ghs_FAKEapp"}
        if path == "app/installations/5" and how == "DELETE":
            self.installed = False
            return 204, None
        if path == "app/hook/deliveries":
            return 200, self.deliveries if hasattr(self, "deliveries") else []
        if not self.installed and who != "ghu_FAKEowner":
            return 401, {"message": "Bad credentials"}
        if path == "user/repos" and how == "POST":
            if who != "ghu_FAKEowner":
                return 403, {"message": "Resource not accessible by integration"}
            r = self.repos[said["name"]] = Repo(said["name"], said.get("private", False), {"README.md": f"# {said['name']}"} if said.get("auto_init") else None)
            return 201, self.about(r)
        if path == "installation/repositories":
            all_ = [self.about(r) for r in self.repos.values()]
            page, per = int(q.get("page", 1)), int(q.get("per_page", 30))
            return 200, {"total_count": len(all_), "repositories": all_[(page - 1) * per:page * per]}
        m = re.fullmatch(r"repos/([^/]+)/([^/]+)(?:/(.*))?", path)
        if not m or m[1] != self.login or m[2] not in self.repos:
            return no
        return self.of(self.repos[m[2]], how, m[3] or "", q, said)

    def of(self, r: Repo, how: str, at: str, q: dict, said: dict):
        no, done = (404, {"message": "Not Found"}), (204, None)
        ref = q.get("ref", "heads/main")
        if at == "":
            if how == "DELETE":
                del self.repos[r.name]
                self.gone.add(r.name)
                return done
            if how == "PATCH":
                r.set.update({k: v for k, v in said.items() if k != "security_and_analysis"})
            return 200, self.about(r)
        if m := re.fullmatch(r"contents/(.*)", at):
            files = r.files(ref)
            if how == "PUT":
                had = files.get(m[1])
                if had is not None and said.get("sha") != sha("blob", had):
                    return 409, {"message": f"{m[1]} does not match"}
                c = r.commit({**files, m[1]: base64.b64decode(said["content"]).decode()}, [r.refs["heads/main"]] if "heads/main" in r.refs else [], said["message"], "heads/main")
                return 200, {"commit": {"sha": c}}
            if m[1] in files:
                return 200, {"content": base64.b64encode(files[m[1]].encode()).decode(), "sha": sha("blob", files[m[1]])}
            below = [f for f in files if f.startswith(m[1] + "/")]
            return (200, [{"path": f, "name": f.rsplit("/", 1)[-1]} for f in below]) if below else no
        if at == "languages":
            return 200, {"Python": 100} if any(f.endswith(".py") for f in r.files()) else {}
        if at.startswith("tarball/"):
            out = io.BytesIO()
            with tarfile.open(fileobj=out, mode="w:gz") as t:
                for name, text in r.files().items():
                    i = tarfile.TarInfo(f"{r.name}-1/{name}")
                    i.size = len(text.encode())
                    t.addfile(i, io.BytesIO(text.encode()))
            return 200, out.getvalue()
        if at == "git/refs" and how == "POST":
            name = said["ref"].removeprefix("refs/")
            if name in r.refs:
                return 422, {"message": "Reference already exists"}
            r.refs[name] = said["sha"]
            return 201, {"ref": said["ref"], "object": {"sha": said["sha"]}}
        if m := re.fullmatch(r"git/ref/(.*)", at):
            return (200, {"ref": f"refs/{m[1]}", "object": {"sha": r.refs[m[1]], "type": "commit"}}) if m[1] in r.refs else no
        if m := re.fullmatch(r"git/matching-refs/(.*)", at):
            return 200, [{"ref": f"refs/{k}", "object": {"sha": v}} for k, v in r.refs.items() if k.startswith(m[1])]
        if m := re.fullmatch(r"git/refs/(.*)", at):
            if m[1] not in r.refs:
                return 422, {"message": "Reference does not exist"}
            if how == "DELETE":
                del r.refs[m[1]]
                return done
            r.refs[m[1]] = said["sha"]
            return 200, {"object": {"sha": said["sha"]}}
        if at == "git/trees" and how == "POST":
            files, self_modes = dict(r.trees.get(said.get("base_tree") or "", {})), r.modes
            for x in said["tree"]:
                if x.get("content") is None:
                    files.pop(x["path"], None)
                else:
                    files[x["path"]] = x["content"]
                    self_modes[x["path"]] = x["mode"]
            return 201, {"sha": r.tree(files)}
        if m := re.fullmatch(r"git/trees/(.*)", at):
            return 200, {"tree": [{"path": p, "type": "blob", "mode": r.modes.get(p, "100644"), "sha": sha("blob", t)} for p, t in r.files(m[1]).items()], "truncated": False}
        if at == "git/commits" and how == "POST":
            return 201, {"sha": r.commit(said["tree"], said["parents"], said["message"])}
        if (m := re.fullmatch(r"(?:git/)?commits/([^/]+)", at)) and (c := r.commits.get(r.refs.get(f"heads/{m[1]}", m[1]))):
            when = {"date": "2026-12-29T08:00:00Z"}
            return 200, {"sha": m[1], "tree": {"sha": c["tree"]}, "committer": when, "commit": {"committer": when, "message": c["message"]}, "parents": [{"sha": p} for p in c["parents"]]}
        if at == "commits":
            return (200, [{"sha": s, "commit": {"committer": {"date": "2026-12-29T08:00:00Z"}}} for s in r.commits]) if r.commits else (409, {"message": "Git Repository is empty."})
        if at.endswith("/check-runs"):
            return 200, {"check_runs": []}
        if at.endswith("secrets/public-key"):
            return 200, {"key": self.box[0], "key_id": "1"}
        if m := re.fullmatch(r"((?:actions|environments/[^/]+))/secrets(?:/(.*))?", at):
            kept = r.secrets.setdefault(m[1], {})
            if how == "PUT":
                kept[m[2]] = self.box[1](said["encrypted_value"])
                return 201, None
            return 200, {"secrets": [{"name": n} for n in kept]}
        if m := re.fullmatch(r"actions/variables(?:/(.*))?", at):
            if how in ("POST", "PATCH"):
                r.variables[said["name"]] = said["value"]
                return done
            return (200, {"value": r.variables[m[1]]}) if m[1] in r.variables else no
        if m := re.fullmatch(r"actions/workflows/(.*)/dispatches", at):
            r.started.append((m[1], said.get("inputs", {})))
            return done
        if at.startswith("actions/workflows/"):
            return 200, {"workflow_runs": [x for x in r.runs if q.get("status") in (None, x.get("status"), x.get("conclusion"))]}
        if m := re.fullmatch(r"actions/runs/(\d+)/cancel", at):
            next(x for x in r.runs if x["id"] == int(m[1])).update(status="completed", conclusion="cancelled")
            return 202, None
        if at.startswith("rulesets") and r.private:
            return 403, {"message": "Upgrade to GitHub Pro or make this repository public to enable this feature."}
        if m := re.fullmatch(r"rulesets(?:/(\d+))?", at):
            if how == "POST":
                r.rulesets.append({"id": len(r.rulesets) + 1, **said})
                return 201, r.rulesets[-1]
            if how == "DELETE":
                r.rulesets = [x for x in r.rulesets if x["id"] != int(m[1])]
                return done
            return 200, next(x for x in r.rulesets if x["id"] == int(m[1])) if m[1] else r.rulesets
        if at == "pulls" and how == "POST":
            r.pulls.append({"number": len(r.pulls) + 1, "state": "open", "title": said["title"], "head": {"ref": said["head"], "sha": r.refs[f"heads/{said['head']}"]}, "base": {"ref": said["base"]}, "body": said["body"], "user": {"login": "standards[bot]", "type": "Bot"}})
            return 201, r.pulls[-1]
        if at == "pulls":
            return 200, [p for p in r.pulls if p["state"] == "open"]
        if m := re.fullmatch(r"pulls/(\d+)/merge", at):
            p = r.pulls[int(m[1]) - 1]
            r.refs["heads/main"], p["state"] = p["head"]["sha"], "closed"
            return 200, {"merged": True}
        if m := re.fullmatch(r"pulls/(\d+)(/.*)?", at):
            return (200, []) if m[2] else (200, r.pulls[int(m[1]) - 1])
        if at in ("collaborators", "issues", "labels", "environments", "vulnerability-alerts", "private-vulnerability-reporting", "keys", "invitations"):
            return (200, []) if how == "GET" and at not in ("vulnerability-alerts", "private-vulnerability-reporting") else done
        if at == "issues" or how in ("POST", "PUT", "PATCH", "DELETE"):
            return 201, {"number": 1}
        return no

    # ---- the browser

    def browser(self, url: str) -> bool:
        """Goes through GitHub's pages as somebody does who presses the one button on each."""
        threading.Thread(target=self._presses, args=(url,), daemon=True).start()
        return True

    def _presses(self, url: str) -> None:
        import urllib.request
        base = url
        if url.startswith("http://127.0.0.1") and "login/oauth" not in url and "/apps/" not in url:
            page = urllib.request.urlopen(url).read().decode()
            form = re.search(r'action="([^"]+)".*?name="manifest" value="([^"]+)"', page, re.S)
            state = urllib.parse.parse_qs(urllib.parse.urlsplit(form[1]).query)["state"][0]
            self.app = json.loads(form[2].replace("&quot;", '"').replace("&lt;", "<").replace("&amp;", "&"))
            with urllib.request.build_opener(_Stays).open(f"{self.app['redirect_url']}?code=made1&state={state}") as r:
                base = r.headers["Location"] or ""
            url = base
        if "/installations/new" in url:
            self.installed = True
            back = next(u for u in self.app["callback_urls"] if self._listens(u))
            urllib.request.urlopen(f"{back}?code=in1&installation_id=5&setup_action=install").read()
        elif "login/oauth/authorize" in url:
            back = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["redirect_uri"][0]
            urllib.request.urlopen(f"{back}?code=in2").read()

    @staticmethod
    def _listens(url: str) -> bool:
        import socket
        at = urllib.parse.urlsplit(url)
        with socket.socket() as s:
            return s.connect_ex((at.hostname, at.port)) == 0


class _Stays(__import__("urllib.request").request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None

    def http_error_303(self, req, fp, code, msg, headers):
        fp.status = 200
        return fp
