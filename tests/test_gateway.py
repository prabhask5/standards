"""The gateway (ci/gateway.py), between something that downloads and upstreams that fail."""

import hashlib
import http.client
import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ci"))
import gateway  # noqa: E402


class Upstream:
    """An origin that answers from a table: a path to (code, headers, body), or to None for one that hangs up."""

    def __init__(self, test, table=None):
        self.table, self.asked = table or {}, []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                outer.asked.append((self.path, self.headers.get("Authorization")))
                got = outer.table.get(self.path, (404, {}, b""))
                if callable(got):
                    got = got(self.headers)
                if got is None:
                    self.close_connection = True
                    return
                code, headers, body = got
                self.send_response(code)
                for k, v in {"Content-Length": str(len(body)), **headers}.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        test.addCleanup(self.server.server_close)
        test.addCleanup(self.server.shutdown)
        self.at = f"127.0.0.1:{self.server.server_port}"
        self.url = f"http://{self.at}"


class Case(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.cache = Path(d.name)

    def start(self, **kw):
        self.gateway = gateway.Gateway(self.cache, **kw)
        server = gateway.serve(self.gateway, "127.0.0.1:0")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.at = f"http://127.0.0.1:{server.server_port}"

    def get(self, url, through=False, **headers):
        # As a package manager does it: the whole address, asked of the proxy.
        to = self.at if through else url
        host = to.removeprefix("http://").partition("/")[0]
        c = http.client.HTTPConnection(host, timeout=20)
        c.request("GET", url if through else url.removeprefix(f"http://{host}"), headers=headers)
        r = c.getresponse()
        got = r.status, r.read(), dict(r.headers)
        c.close()
        return got


class Packages(Case):
    def test_what_is_fixed_is_fetched_once_and_what_changes_each_time(self):
        up = Upstream(self, {"/pool/a_1.deb": (200, {}, b"package"), "/dists/InRelease": (200, {"Last-Modified": "x"}, b"index 1")})
        self.start()
        for _ in range(2):
            self.assertEqual(self.get(up.url + "/pool/a_1.deb", True)[:2], (200, b"package"))
            self.assertEqual(self.get(up.url + "/dists/InRelease", True)[:2], (200, b"index 1"))
        self.assertEqual([p for p, _ in up.asked].count("/pool/a_1.deb"), 1)
        self.assertEqual([p for p, _ in up.asked].count("/dists/InRelease"), 2)

    def test_an_outage_is_answered_from_what_was_kept(self):
        up = Upstream(self, {"/dists/InRelease": (200, {}, b"index 1")})
        self.start()
        self.get(up.url + "/dists/InRelease", True)
        for broken in (None, (503, {}, b"down"), (200, {"Content-Length": "100"}, b"half of")):
            up.table["/dists/InRelease"] = broken
            self.assertEqual(self.get(up.url + "/dists/InRelease", True)[:2], (200, b"index 1"), broken)
        self.assertEqual(self.gateway.counts["stale"], 3)
        up.table.clear()
        up.table["/never/seen"] = (503, {}, b"")
        self.assertEqual(self.get(up.url + "/never/seen", True)[0], 502)

    def test_another_mirror_is_asked_when_one_fails(self):
        bad, good = Upstream(self, {"/x/Packages": (500, {}, b"")}), Upstream(self, {"/x/Packages": (200, {}, b"list")})
        self.start()
        with mock.patch.dict(gateway.MIRRORS, {bad.at: [bad.at, good.at]}):
            self.assertEqual(self.get(bad.url + "/x/Packages", True)[:2], (200, b"list"))
        self.assertEqual(self.gateway.counts["other_mirror"], 1)

    def test_what_is_not_there_is_not_there(self):
        up = Upstream(self)
        self.start()
        self.assertEqual(self.get(up.url + "/none", True)[0], 404)

    def test_the_next_run_finds_what_this_one_kept_and_only_so_much(self):
        up = Upstream(self, {f"/{n}.deb": (200, {}, bytes(1000)) for n in range(4)})
        self.start()
        for n in range(4):
            self.get(f"{up.url}/{n}.deb", True)
        cache = gateway.Cache(self.cache / "packages")
        cache.prune(2500)
        self.assertEqual(sum(1 for n in range(4) if cache.get(f"{up.url}/{n}.deb")), 2)

    def test_a_part_of_a_file_can_be_asked_for(self):
        up = Upstream(self, {"/a.rpm": (200, {}, b"0123456789")})
        self.start()
        code, body, headers = self.get(up.url + "/a.rpm", True, Range="bytes=3-5")
        self.assertEqual((code, body, headers["Content-Range"]), (206, b"345", "bytes 3-5/10"))

    def test_https_goes_through_untouched(self):
        up = Upstream(self, {"/a": (200, {}, b"through")})
        self.start()
        c = http.client.HTTPConnection(self.at.removeprefix("http://"), timeout=20)
        c.set_tunnel(up.at)
        c.request("GET", "/a")
        self.assertEqual(c.getresponse().read(), b"through")
        c.close()


class Images(Case):
    BLOB = b"a layer"
    DIGEST = "sha256:" + hashlib.sha256(BLOB).hexdigest()

    def test_the_first_source_that_has_it_answers_and_the_store_is_last(self):
        google, hub, store = Upstream(self), Upstream(self), Upstream(self)
        store.table = {"/v2/o/standards-supply/manifests/library-redis-8": (200, {"Content-Type": "application/x", "Docker-Content-Digest": "sha256:1"}, b"{}")}
        self.start(hub=[google.url, hub.url])
        with mock.patch.object(self.gateway, "sources", side_effect=lambda path: [(google.url, path, False), (hub.url, path, False), (store.url, "/v2/o/standards-supply/manifests/library-redis-8", True)]):
            code, body, headers = self.get(self.at + "/v2/library/redis/manifests/8?ns=docker.io")
        self.assertEqual((code, body, headers["Docker-Content-Digest"]), (200, b"{}", "sha256:1"))
        self.assertEqual(self.gateway.counts["from_store"], 1)

    def test_the_stores_names(self):
        self.start(store="ghcr.io/o/standards-supply")
        self.assertEqual(self.gateway.sources("/v2/library/postgres/manifests/16")[-1], ("https://ghcr.io", "/v2/o/standards-supply/manifests/library-postgres-16", True))
        self.assertEqual(self.gateway.sources(f"/v2/library/postgres/blobs/{self.DIGEST}")[-1][1], f"/v2/o/standards-supply/blobs/{self.DIGEST}")

    def test_a_layer_is_fetched_once_with_the_token_the_registry_asks_for(self):
        hub = Upstream(self)
        path = f"/v2/library/redis/blobs/{self.DIGEST}"
        hub.table = {
            "/token?service=hub&scope=repository%3Alibrary%2Fredis%3Apull": (200, {}, json.dumps({"token": "FAKEtoken"}).encode()),
            path: lambda h: (200, {}, self.BLOB) if h.get("Authorization") == "Bearer FAKEtoken" else (401, {"WWW-Authenticate": f'Bearer realm="{hub.url}/token",service="hub",scope="repository:library/redis:pull"'}, b""),
        }
        self.start(hub=[hub.url])
        for _ in range(2):
            self.assertEqual(self.get(self.at + path)[:2], (200, self.BLOB))
        self.assertEqual([a for p, a in hub.asked if p == path], [None, "Bearer FAKEtoken"])

    def test_what_nobody_has_is_said_so_that_docker_goes_on(self):
        self.start(hub=[Upstream(self).url])
        self.assertEqual(self.get(self.at + "/v2/library/none/manifests/1")[0], 404)
        self.assertEqual(self.get(self.at + "/v2/")[0], 200)


class Page(Case):
    def test_the_outside(self):
        self.start()
        self.assertEqual(self.get(self.at + "/outside")[:2], (200, b"outside\n"))


if __name__ == "__main__":
    unittest.main()
