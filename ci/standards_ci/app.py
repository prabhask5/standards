"""The GitHub App that stands for its owner everywhere: on this computer, in CI and in the dashboard
(ARCHITECTURE.md § Setting it up). Its key signs a word good for ten minutes, and GitHub gives a token for an hour in
its place. Python brings no RSA, and signing with it is one line of arithmetic."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

API = os.environ.get("GITHUB_API_URL", "https://api.github.com")
MOST = 50 * 60  # seconds a token is used for: GitHub ends it after an hour

# Each is one that something of standards uses, and no more. (Whatever is added here has to be accepted once at GitHub.)
RIGHTS = {"metadata": "read", "administration": "write", "contents": "write", "workflows": "write", "pull_requests": "write", "issues": "write",
          "actions": "write", "checks": "write", "statuses": "write", "actions_variables": "write", "secrets": "write", "environments": "write",
          "vulnerability_alerts": "write"}
EVENTS = ["pull_request", "pull_request_review", "issue_comment", "check_run", "workflow_job", "workflow_run", "status", "push", "release", "repository"]


class Wrong(Exception):
    """The key or the App is not what GitHub knows."""


def _numbers(der: bytes) -> list[int]:
    """The numbers of an RSA key in DER: PKCS#1, or PKCS#8 around it."""
    def item(at: int):
        kind, size, at = der[at], der[at + 1], at + 2
        if size & 0x80:
            n = size & 0x7F
            size, at = int.from_bytes(der[at:at + n], "big"), at + n
        return kind, at, at + size
    _, at, _ = item(0)
    out: list[int] = []
    while len(out) < 9 and at < len(der):
        kind, begins, ends = item(at)
        if kind == 2:
            out.append(int.from_bytes(der[begins:ends], "big"))
        elif kind == 4:  # PKCS#8 holds the other form in here
            return _numbers(der[begins:ends])
        at = ends
    return out


def word(app: int | str, pem: str, now: float | None = None) -> str:
    """The App's own word (RS256)."""
    body = "".join(re.sub(r"-----[^-]+-----", "", pem.replace("\\n", "\n")).split())
    try:
        _, n, e, d, *_ = _numbers(base64.b64decode(body, validate=True))
    except (ValueError, IndexError):
        raise Wrong("that is not the key GitHub made for the App: it is a file that ends in .pem") from None
    now = int(now or time.time())

    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")
    said = b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode()) + "." + b64(json.dumps({"iat": now - 60, "exp": now + 540, "iss": str(app)}).encode())
    size = (n.bit_length() + 7) // 8
    digest = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(said.encode()).digest()
    padded = b"\x00\x01" + b"\xff" * (size - len(digest) - 3) + b"\x00" + digest
    return f"{said}.{b64(pow(int.from_bytes(padded, 'big'), d, n).to_bytes(size, 'big'))}"


def ask(method: str, path: str, bearer: str = "", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(path if path.startswith("http") else f"{API}/{path}", data=data, method=method, headers={
        "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "standards", **({"Authorization": f"Bearer {bearer}"} if bearer else {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"{}")


def installation(app: int | str, pem: str, owner: str = "") -> dict | None:
    """Where the App is installed for its owner; None before it is."""
    try:
        found = ask("GET", "app/installations?per_page=100", word(app, pem))
    except urllib.error.HTTPError as e:
        if e.code in (401, 404):
            raise Wrong(f"GitHub has no App {app} with this key") from None
        raise
    return next((i for i in found if not owner or i["account"]["login"].lower() == owner.lower()), None)


_kept: dict[str, tuple[float, str]] = {}
_lock = threading.Lock()


def token(app: int | str, pem: str, owner: str = "") -> str:
    """A token of the App's, a new one before the last ends: a trial of all repositories takes hours."""
    with _lock:
        until, was = _kept.get(str(app), (0.0, ""))
        if time.monotonic() < until:
            return was
        at = installation(app, pem, owner)
        if not at:
            raise Wrong("the App is not installed yet")
        got = ask("POST", f"app/installations/{at['id']}/access_tokens", word(app, pem))["token"]
        _kept[str(app)] = (time.monotonic() + MOST, got)
        return got


def given() -> str:
    """The token of the App whose key this job was given, or nothing."""
    app, pem = os.environ.get("STANDARDS_APP_ID", ""), os.environ.get("STANDARDS_APP_KEY", "")
    return token(app, pem, os.environ.get("GITHUB_REPOSITORY_OWNER", "")) if app and pem else ""
