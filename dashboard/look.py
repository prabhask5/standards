#!/usr/bin/env python3
"""The interface of this checkout over the data of a dashboard that runs, to be looked at on this computer.

    npm --prefix dashboard/web run build
    python3 dashboard/look.py https://ci.example.com             # http://localhost:8099 until it is stopped
    python3 dashboard/look.py https://ci.example.com --walk DIR  # goes through every page, and leaves pictures there

The demo is made up, and what is real is longer, older and odder. It reads only: whatever would change something is
refused here and never sent. The token of Settings, API tokens, is in STANDARDS_TOKEN and goes to that address alone.
--walk needs Playwright, as the browser tests do (dashboard/web).
"""

import argparse
import http.server
import json
import mimetypes
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUILT = HERE / "dist"
# A token is no sign-in, and may not read who else has one: this is said for it.
FOR_IT = {
    "session": {"passcode": True, "digits": 6, "signed_in": True, "choose": False, "github": True, "passkey": False, "wait": 0},
    "push": {"key": "", "on": False, "gone": False, "devices": []},
    "devices": [{"id": "this", "name": "This computer", "seen": "2026-01-01T00:00:00Z", "this": True}],
    "passkeys": [],
    "tokens": [],
}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


OPEN = urllib.request.build_opener(NoRedirect)


def page(address: str, token: str) -> type[http.server.BaseHTTPRequestHandler]:
    class Page(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def says(self, status: int, kind: str, data: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def refuses(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.says(403, "application/json", b'{"error":{"code":"reads_only","message":"This only looks. Nothing was sent."}}')

        do_POST = do_PUT = do_DELETE = do_PATCH = refuses

        def do_GET(self) -> None:
            path = self.path.partition("?")[0]
            if (name := path.removeprefix("/api/v1/")) in FOR_IT:
                return self.says(200, "application/json", json.dumps(FOR_IT[name]).encode())
            if path.startswith("/api/"):
                return self.passes()
            file = (BUILT / path.lstrip("/")).resolve()
            if not file.is_file() or BUILT not in file.parents:
                file = BUILT / "index.html"
            data = file.read_bytes()
            if file.name == "index.html":
                data = data.replace(b'="./', b'="/')
            self.says(200, mimetypes.guess_type(file.name)[0] or "application/octet-stream", data)

        def passes(self) -> None:
            ask = urllib.request.Request(address + self.path, headers={"Authorization": f"Bearer {token}", "Accept": self.headers.get("Accept", "*/*"), "User-Agent": "standards-look"})
            try:
                got = OPEN.open(ask, timeout=90)
            except urllib.error.HTTPError as e:
                got = e
            except OSError:
                return self.says(502, "text/plain", b"no answer")
            with got:
                if "event-stream" not in got.headers.get("Content-Type", ""):
                    return self.says(got.status, got.headers.get("Content-Type", "application/json"), got.read())
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                try:
                    while some := got.read1(4096):
                        self.wfile.write(some)
                        self.wfile.flush()
                except OSError:
                    pass  # (whoever listened has gone)

    return Page


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("address")
    p.add_argument("--port", type=int, default=8099)
    p.add_argument("--walk", metavar="DIR", help="goes through every page and leaves its pictures there")
    args = p.parse_args()
    token = os.environ.get("STANDARDS_TOKEN", "").strip()
    if not token:
        sys.exit("STANDARDS_TOKEN is empty: make a token under Settings, API tokens")
    if not (BUILT / "index.html").is_file():
        sys.exit("the interface is not built yet: npm --prefix dashboard/web run build")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), page(args.address.rstrip("/"), token))
    server.daemon_threads = True
    server.handle_error = lambda *_: None  # (a page that was left before its answer came)
    if not args.walk:
        print(f"http://localhost:{args.port}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        return 0
    threading.Thread(target=server.serve_forever, daemon=True).start()
    env = {k: v for k, v in os.environ.items() if k != "STANDARDS_TOKEN"}
    return subprocess.run(["node", "look.mjs", f"http://localhost:{args.port}", str(Path(args.walk).resolve())], cwd=HERE / "web", env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
