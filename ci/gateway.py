#!/usr/bin/env python3
"""The way out for what a test's machines and Docker download (ARCHITECTURE.md § The gateway).

    gateway.py --at 127.0.0.1:8098 --cache DIR [--store ghcr.io/OWNER/standards-supply] [--stats FILE]

One small server with three jobs:

- **A mirror of Docker Hub** (`registry-mirrors`): each image from Google's copy, else Docker Hub, else
  the store standards fills every night.
- **A proxy for package managers**: what comes over plain HTTP is kept, asked of another mirror when
  one fails or stalls, and served from what was kept when all of them do. HTTPS goes through as it is.
- **A page at /outside**, which stands for the internet in a test of whether a machine gets out.

What it keeps is only ever handed back as it came: package managers check signatures and digests, and
Docker checks digests, so a wrong answer is refused by whoever asked."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import http.client
import json
import os
import re
import select
import shutil
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STALL = 25                 # seconds without a byte before another source is asked
KEEP = 600 * 1024 * 1024   # packages kept for the next run; the least used go first
OUTSIDE = b"outside\n"

# The same files under other names. A host that is not here is asked twice.
MIRRORS = {
    "archive.ubuntu.com": ["archive.ubuntu.com", "azure.archive.ubuntu.com", "us.archive.ubuntu.com"],
    "security.ubuntu.com": ["security.ubuntu.com", "azure.archive.ubuntu.com", "archive.ubuntu.com"],
    "deb.debian.org": ["deb.debian.org", "ftp.us.debian.org", "debian-archive.trafficmanager.net"],
    "cdn.opensuse.org": ["cdn.opensuse.org", "download.opensuse.org"],
    "download.opensuse.org": ["download.opensuse.org", "cdn.opensuse.org"],
}
# A name that is only ever one file: a package of a version, or an index under its digest.
FIXED = re.compile(r"\.(deb|udeb|rpm|drpm|zst|xz|gz|zck|apk)$|/by-hash/")
MANIFESTS = ", ".join(("application/vnd.oci.image.index.v1+json", "application/vnd.oci.image.manifest.v1+json",
                       "application/vnd.docker.distribution.manifest.list.v2+json", "application/vnd.docker.distribution.manifest.v2+json"))


class Gone(Exception):
    """No source had it."""


class Cache:
    """Files by the digest of what was asked for, each with the headers it came with."""

    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)

    def path(self, key: str) -> Path:
        return self.folder / hashlib.sha256(key.encode()).hexdigest()

    def get(self, key: str) -> tuple[Path, dict] | None:
        p = self.path(key)
        try:
            about = json.loads(p.with_suffix(".json").read_text())
            if p.stat().st_size != about["size"]:
                return None
            os.utime(p)
            return p, about["headers"]
        except (OSError, ValueError, KeyError):
            return None

    @contextlib.contextmanager
    def put(self, key: str, headers: dict):
        """A file to write into; it counts once it is whole."""
        fd, name = tempfile.mkstemp(dir=self.folder, suffix=".part")
        try:
            with os.fdopen(fd, "wb") as f:
                yield f
            p = self.path(key)
            p.with_suffix(".json").write_text(json.dumps({"key": key, "size": os.path.getsize(name), "headers": headers}))
            os.replace(name, p)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(name)

    def prune(self, most: int) -> None:
        files = sorted((p for p in self.folder.iterdir() if not p.suffix), key=lambda p: p.stat().st_mtime, reverse=True)
        room = most
        for p in files:
            room -= p.stat().st_size
            if room < 0:
                p.unlink()
                p.with_suffix(".json").unlink(missing_ok=True)


class Gateway:
    def __init__(self, cache: Path, store: str = "", stats: Path | None = None, hub: list[str] | None = None):
        self.packages, self.blobs = Cache(cache / "packages"), Cache(cache / "blobs")
        self.store, self.stats = store, stats
        self.hub = hub or ["https://mirror.gcr.io", "https://registry-1.docker.io"]
        self.counts = {"hits": 0, "misses": 0, "stale": 0, "from_store": 0, "other_mirror": 0, "failed": [], "images": {}}
        self.tokens: dict[str, tuple[str, float]] = {}
        self.lock = threading.Lock()

    def count(self, what: str, name: str = "") -> None:
        with self.lock:
            if what == "failed":
                self.counts["failed"] = (self.counts["failed"] + [name])[-50:]
            else:
                self.counts[what] += 1
            if self.stats:
                self.stats.write_text(json.dumps(self.counts))

    def served(self, path: str, by: str) -> None:
        """An image somebody asked for by name: what the supply has to have in its store."""
        name, kind, ref = re.match(r"/v2/(.+)/(manifests|blobs)/(.+)$", path).groups()
        if kind == "manifests" and not ref.startswith("sha256:"):
            with self.lock:
                self.counts["images"][f"{name}:{ref}"] = by

    # ---- fetching

    def open(self, url: str, headers: dict, method: str = "GET"):
        request = urllib.request.Request(url, headers={"User-Agent": "standards-gateway", **headers}, method=method)
        return urllib.request.build_opener(urllib.request.ProxyHandler({}), _KeepHost).open(request, timeout=STALL)

    def registry(self, base: str, path: str, headers: dict, method: str = "GET"):
        """One request of a registry, with the anonymous token it asks for."""
        repository = path.split("/v2/", 1)[1].rsplit("/manifests/", 1)[0].rsplit("/blobs/", 1)[0]
        key = f"{base} {repository}"
        token, until = self.tokens.get(key, ("", 0))
        for _ in range(2):
            more = {"Authorization": f"Bearer {token}"} if token and until > time.time() else {}
            try:
                return self.open(base + path, {**headers, **more}, method)
            except urllib.error.HTTPError as e:
                asked = dict(re.findall(r'(\w+)="([^"]*)"', e.headers.get("WWW-Authenticate", "")))
                if e.code != 401 or "realm" not in asked:
                    raise
                query = urllib.parse.urlencode({"service": asked.get("service", ""), "scope": asked.get("scope") or f"repository:{repository}:pull"})
                with self.open(f"{asked['realm']}?{query}", {}) as r:
                    got = json.load(r)
                token, until = got.get("token") or got["access_token"], time.time() + min(got.get("expires_in", 300), 300) - 20
                self.tokens[key] = token, until
        raise Gone(path)

    def sources(self, path: str) -> list[tuple[str, str, bool]]:
        """Where an image's file may come from: (registry, its path there, whether it is the store)."""
        out = [(base, path, False) for base in self.hub]
        if self.store:
            base, repository = home(self.store)
            name, kind, ref = re.match(r"/v2/(.+)/(manifests|blobs)/(.+)$", path).groups()
            # One package holds them all: a tag says which image, a digest says itself.
            there = ref if ref.startswith("sha256:") else slug(name, ref)
            out.append((base, f"/v2/{repository}/{kind}/{there}", True))
        return out

    def image(self, path: str, method: str):
        """(headers, a readable body or a path) of a manifest or a blob of Docker Hub's."""
        fixed = "sha256:" in path
        kept = self.blobs.get(path)
        if kept and fixed:
            self.count("hits")
            return kept[1], kept[0]
        for base, there, ours in self.sources(path):
            try:
                with self.registry(base, there, {"Accept": MANIFESTS} if "/manifests/" in path else {}) as r:
                    headers = {k: r.headers[k] for k in ("Content-Type", "Docker-Content-Digest") if r.headers.get(k)}
                    with self.blobs.put(path, headers) as f:
                        copy(r, f)
            except (OSError, Gone, http.client.HTTPException) as e:
                self.count("failed", f"{base}{there}: {e}")
                continue
            self.served(path, "store" if ours else "hub")
            self.count("from_store" if ours else "misses")
            p, headers = self.blobs.get(path) or (None, None)
            if p:
                return headers, p
        if kept:  # a tag whose image was here a moment ago
            self.served(path, "kept")
            self.count("stale")
            return kept[1], kept[0]
        self.served(path, "nobody")
        raise Gone(path)

    def package(self, url: str):
        """(headers, path) of a file over plain HTTP: from the mirrors in turn, else as it last was."""
        kept = self.packages.get(url)
        at = urllib.parse.urlsplit(url)
        if kept and FIXED.search(at.path):
            self.count("hits")
            return kept[1], kept[0]
        missing = None
        for n, host in enumerate(MIRRORS.get(at.netloc, [at.netloc] * 2)):
            path = at.path
            if host in ("azure.archive.ubuntu.com", "archive.ubuntu.com") and not path.startswith("/ubuntu/"):
                continue
            try:
                with self.open(urllib.parse.urlunsplit(at._replace(netloc=host)), {}) as r:
                    headers = {k: r.headers[k] for k in ("Content-Type", "Last-Modified", "ETag") if r.headers.get(k)}
                    with self.packages.put(url, headers) as f:
                        copy(r, f)
            except urllib.error.HTTPError as e:
                missing = e.code if e.code in (404, 410) else missing
                self.count("failed", f"{host}{path}: {e.code}")
                continue
            except (OSError, http.client.HTTPException) as e:
                self.count("failed", f"{host}{path}: {e}")
                continue
            self.count("misses")
            if n:
                self.count("other_mirror")
            got = self.packages.get(url)
            if got:
                return got[1], got[0]
        if kept:
            self.count("stale")
            return kept[1], kept[0]
        if missing:  # it is not there, which package managers ask and expect
            raise FileNotFoundError(url)
        raise Gone(url)


class _KeepHost(urllib.request.HTTPRedirectHandler):
    """A registry sends to a store that refuses a request carrying its own token."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new and urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
            for where in (new.headers, new.unredirected_hdrs):
                where.pop("Authorization", None)
        return new


def home(store: str) -> tuple[str, str]:
    """`ghcr.io/owner/name` as the registry's address and the repository in it."""
    scheme, _, rest = store.rpartition("://")
    host, _, repository = rest.partition("/")
    return f"{scheme or 'https'}://{host}", repository


def slug(name: str, tag: str) -> str:
    """The store's tag for an image of Docker Hub's: `library/postgres`, `16` is `library-postgres-16`."""
    text = re.sub(r"[^A-Za-z0-9_.-]+", "-", f"{name}-{tag}")
    return text if len(text) <= 120 else f"{text[:100]}-{hashlib.sha256(text.encode()).hexdigest()[:12]}"


def copy(source, sink) -> None:
    """All of an answer, or an error: an answer that ends early is no answer."""
    said, got = source.headers.get("Content-Length"), 0
    while chunk := source.read(1 << 16):
        sink.write(chunk)
        got += len(chunk)
    if said and int(said) != got:
        raise OSError(f"ended after {got} of {said} bytes")


def handler(gateway: Gateway):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def answer(self, code: int, headers: dict, body: Path | bytes) -> None:
            size = len(body) if isinstance(body, bytes) else body.stat().st_size
            first, last = 0, size - 1
            asked = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
            if code == 200 and asked and int(asked[1]) < size:
                first, last = int(asked[1]), min(int(asked[2] or last), last)
                code, headers = 206, {**headers, "Content-Range": f"bytes {first}-{last}/{size}"}
            self.send_response(code)
            for k, v in {**headers, "Content-Length": str(last - first + 1 if size else 0)}.items():
                self.send_header(k, v)
            self.end_headers()
            if self.command == "HEAD":
                return
            if isinstance(body, bytes):
                self.wfile.write(body[first:last + 1])
                return
            with body.open("rb") as f:
                f.seek(first)
                left = last - first + 1
                while left and (chunk := f.read(min(1 << 16, left))):
                    self.wfile.write(chunk)
                    left -= len(chunk)

        def do_GET(self):
            try:
                if self.path.startswith("http://"):
                    if urllib.parse.urlsplit(self.path).path == "/outside":
                        return self.answer(200, {"Content-Type": "text/plain"}, OUTSIDE)
                    return self.answer(200, *gateway.package(self.path))
                if self.path in ("/v2", "/v2/"):
                    return self.answer(200, {"Docker-Distribution-Api-Version": "registry/2.0"}, b"{}")
                if re.match(r"/v2/.+/(manifests|blobs)/", self.path):
                    return self.answer(200, *gateway.image(self.path.partition("?")[0], self.command))
                if self.path == "/outside":
                    return self.answer(200, {"Content-Type": "text/plain"}, OUTSIDE)
                self.answer(404, {}, b"")
            except FileNotFoundError:
                self.answer(404, {}, b"")
            except Gone as e:  # Docker goes on to Docker Hub by itself, a package manager to its next mirror
                self.answer(404 if self.path.startswith("/v2/") else 502, {}, f"no source has {e}\n".encode())
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True

        do_HEAD = do_GET

        def do_CONNECT(self):
            host, _, port = self.path.partition(":")
            for wait in (0, 2, 5):
                time.sleep(wait)
                try:
                    there = socket.create_connection((host, int(port or 443)), timeout=STALL)
                    break
                except OSError as e:
                    gateway.count("failed", f"{self.path}: {e}")
            else:
                return self.answer(502, {}, b"")
            self.send_response(200, "Connected")
            self.end_headers()
            self.close_connection = True
            here, ends = self.connection, {}
            ends[here], ends[there] = there, here
            with there:
                while True:
                    ready, _, _ = select.select([here, there], [], [], 300)
                    if not ready:
                        return
                    for s in ready:
                        try:
                            data = s.recv(1 << 16)
                            if not data:
                                return
                            ends[s].sendall(data)
                        except OSError:
                            return

    return Handler


def serve(gateway: Gateway, at: str) -> ThreadingHTTPServer:
    host, _, port = at.partition(":")
    server = ThreadingHTTPServer((host, int(port)), handler(gateway))
    server.daemon_threads = True
    return server


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--at")
    ap.add_argument("--cache", required=True)
    ap.add_argument("--store", default="")
    ap.add_argument("--stats")
    ap.add_argument("--prune", action="store_true", help="leave of the packages only what is worth keeping for the next run, and end")
    args = ap.parse_args(argv)
    cache = Path(args.cache)
    if args.prune:
        Cache(cache / "packages").prune(KEEP)
        shutil.rmtree(cache / "blobs", ignore_errors=True)
        return 0
    serve(Gateway(cache, args.store, Path(args.stats) if args.stats else None), args.at).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
