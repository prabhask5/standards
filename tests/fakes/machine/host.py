#!/usr/bin/env python3
"""The smallest host of a machine: it does what docs/machines.md asks of one, checks GitHub's word on the run as a
host has to, gives the worker a few commands and says in the end whether everything came as it should. Whoever writes
a host of their own can read it as an example.

    host.py --begin http://127.0.0.1:8099/machines/try --system linux    starts it and goes on"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

ISSUER = "https://token.actions.githubusercontent.com"
SHA256 = bytes.fromhex("3031300d060960864801650304020105000420")  # what PKCS#1 puts before a SHA-256

# What somebody would do on the machine: a command, and what its output has to have in it.
WORK = {
    "linux": [("pwd", os.environ.get("GITHUB_WORKSPACE", "/")), ("git status --porcelain | wc -l", "0"), ("docker run --rm hello-world", "Hello from Docker"),
              ("test -w /dev/kvm && echo it has KVM", "it has KVM"), ("env | grep -c 'ACTIONS_ID_TOKEN\\|GH_TOKEN' ; echo counted", "0\ncounted"), ("echo said >&2; exit 3", "said"),
              ("node --version; go version; ls ~/.cache/ms-playwright", "chromium")],
    "macos": [("pwd", os.environ.get("GITHUB_WORKSPACE", "/")), ("xcodebuild -version", "Xcode 27"), ("xcrun simctl list devices booted", "Booted"),
              ("xcrun simctl openurl $SIMULATOR_UDID https://example.com; for i in 1 2 3 4 5 6; do sleep 10; axe describe-ui --udid $SIMULATOR_UDID > $TMPDIR/ui.json && break; done; grep -q role_description $TMPDIR/ui.json && echo read", "read"),
              ("axe tap -x 200 -y 400 --udid $SIMULATOR_UDID && echo tapped", "tapped"),
              ("xcrun simctl io $SIMULATOR_UDID screenshot $TMPDIR/a.png && echo pictured", "pictured"), ("env | grep -c 'ACTIONS_ID_TOKEN\\|GH_TOKEN' ; echo counted", "0\ncounted")],
}


def b64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def github_keys() -> dict[str, tuple[int, int]]:
    with urllib.request.urlopen(f"{ISSUER}/.well-known/jwks", timeout=20) as r:
        return {k["kid"]: (int.from_bytes(b64(k["n"])), int.from_bytes(b64(k["e"]))) for k in json.load(r)["keys"]}


def claims(token: str, keys: dict[str, tuple[int, int]]) -> dict:
    """What GitHub says of the run, or ValueError where the signature is not its."""
    head, body, sign = token.split(".")
    about = json.loads(b64(head))
    if about.get("alg") != "RS256" or about.get("kid") not in keys:
        raise ValueError("not signed with a key of GitHub's")
    n, e = keys[about["kid"]]
    size = (n.bit_length() + 7) // 8
    want = SHA256 + hashlib.sha256(f"{head}.{body}".encode()).digest()
    if pow(int.from_bytes(b64(sign)), e, n).to_bytes(size) != b"\x00\x01" + b"\xff" * (size - len(want) - 3) + b"\x00" + want:
        raise ValueError("the signature is wrong")
    return json.loads(b64(body))


def wrong(c: dict, want: dict, now: float) -> str | None:
    """Why a run is not the one that was asked for: the checks of docs/machines.md, in its order."""
    if c.get("iss") != ISSUER:
        return "it is not GitHub's word"
    if c.get("aud") != want["audience"]:
        return "it was meant for somebody else"
    if not float(c.get("nbf", 0)) - 60 <= now <= float(c.get("exp", 0)):
        return "it is too old"
    if c.get("repository") != want["repository"]:
        return "another repository"
    if c.get("event_name") != "workflow_dispatch" and not want.get("any_event"):
        return "nobody asked for this run"
    if not str(c.get("job_workflow_ref", "")).startswith(want["workflow"]):
        return "another workflow"
    if want.get("run") and str(c.get("run_id")) != str(want["run"]):
        return "another run"
    return None


class Host:
    """One machine's host. `keys` is what GitHub signs with."""

    def __init__(self, want: dict, keys, work: list[tuple[str, str]], now=time.time):
        self.want, self.keys, self.work, self.now = want, keys, list(work), now
        self.key, self.hello, self.states, self.done = "", None, [], []
        self.given, self.program = 0, None
        self.gone = False  # nobody needs the machine any more: every letter is answered 410
        self.lock = threading.Lock()

    def answer(self, path: str, bearer: str, raw: bytes) -> tuple[int, dict]:
        with self.lock:
            if self.gone:
                return 410, {}
            if path == "/hello":
                if self.key:
                    return 409, {"error": "this machine is there already"}
                body = json.loads(raw)
                try:
                    c = claims(bearer, self.keys())
                except (ValueError, KeyError, OSError) as e:
                    return 401, {"error": str(e)}
                why = wrong(c, self.want, self.now()) or (None if str(c["run_id"]) == str(body.get("run")) else "it says it is another run")
                if why:
                    return 403, {"error": why}
                self.key, self.hello = secrets.token_urlsafe(32), body
                return 200, {"key": self.key, **({"program": self.program} if self.program else {})}
            if not self.key or not secrets.compare_digest(bearer, self.key):
                return 401, {}
            if path == "/state":
                self.states.append(json.loads(raw))
                return 200, {}
            if path.startswith("/next"):
                if self.done and "code" not in self.done[-1]:
                    return 200, {}  # one at a time; a host that has nothing to give waits a little before it says so
                if self.given == len(self.work):
                    return 410, {}
                self.given += 1
                self.done.append({"output": ""})
                return 200, {"work": {"n": self.given, "do": "run", "run": self.work[self.given - 1][0]}}
            what, _, n = path.removeprefix("/").partition("?")[0].partition("/")
            if what in ("said", "came") and n.isdigit() and 0 < int(n) <= len(self.done):
                x = self.done[int(n) - 1]
                if what == "said":
                    x["output"] += raw.decode("utf-8", "replace")
                    return 200, {"have": 0}
                x.update(json.loads(raw))
                return 200, {}
        return 404, {}

    def verdict(self) -> dict:
        said, good = [], True

        def check(ok: bool, text: str) -> None:
            nonlocal good
            good = good and ok
            said.append(f"{'✓' if ok else '✗'} {text}")
        check(self.hello is not None, f"it proved which run it is: {self.hello}")
        doing = [s.get("doing") for s in self.states if s["state"] == "preparing"]
        check(bool(doing), f"it said what it was getting ready: {', '.join(map(str, doing))}")
        ready = next((s for s in self.states if s["state"] == "ready"), {})
        check(bool(ready.get("tools")), f"it was ready with {ready.get('tools')}")
        check(not ready.get("lacks"), f"it lacked {ready.get('lacks') or 'nothing'}")
        for n, (command, wants) in enumerate(self.work):
            got = {"code": None, **self.done[n]} if n < len(self.done) else {"code": None, "output": "it was never run"}
            check(wants in got["output"], f"`{command}` ended with {got['code']}: {got['output'].strip()[:300]}")
        check(bool(self.states) and self.states[-1].get("state") == "ended" and self.states[-1].get("why") == "exit", f"its last word: {self.states[-1:]}")
        return {"good": good, "said": said}


def serve(host: Host, port: int, under: str) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_a):
            pass

        def _send(self, status: int, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):  # noqa: N802
            self._send(200, host.verdict() if self.path == f"{under}/verdict" else {})

        def do_POST(self):  # noqa: N802
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self._send(*(host.answer(self.path.removeprefix(under), self.headers.get("Authorization", "").removeprefix("Bearer "), body) if self.path.startswith(under) else (404, {})))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--begin", metavar="ADDRESS")
    ap.add_argument("--serve", metavar="ADDRESS")
    ap.add_argument("--system", choices=sorted(WORK), default="linux")
    args = ap.parse_args()
    at = urlsplit(args.begin or args.serve or "")
    if args.begin:
        with open(os.path.join(os.environ.get("RUNNER_TEMP", "/tmp"), "stand-in.log"), "wb") as log:
            subprocess.Popen([sys.executable, __file__, "--serve", args.begin, "--system", args.system], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        for _ in range(100):
            try:
                urllib.request.urlopen(args.begin, timeout=2).close()
                return 0
            except OSError:
                time.sleep(0.1)
        return 1
    env = os.environ
    want = {"audience": f"{at.scheme}://{at.netloc}", "repository": env["GITHUB_REPOSITORY"], "run": env["GITHUB_RUN_ID"], "any_event": True,
            "workflow": f"{env.get('GITHUB_REPOSITORY_OWNER')}/standards/.github/workflows/machine.yml@"}
    serve(Host(want, github_keys, WORK[args.system]), at.port or 80, at.path.rstrip("/"))
    threading.Event().wait()
    return 0


if __name__ == "__main__":
    sys.exit(main())
