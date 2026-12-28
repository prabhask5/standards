"""What a machine of another service than GitHub is given (docs/machines.md, Other services). The whole of one, from the
command to its sleep, is tried in dashboard/sources_test.go; here is what is fetched, from places made up here."""

import functools
import hashlib
import http.server
import io
import json
import os
import platform
import sys
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ci"))
from standards_ci import machine, outside, providers  # noqa: E402


def packed(folder: str, name: str, text: str) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        about = tarfile.TarInfo(f"{folder}/bin/{name}")
        about.size, about.mode = len(text), 0o755
        t.addfile(about, io.BytesIO(text.encode()))
    return out.getvalue()


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_a):
        pass


class Fetched(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.web, self.to, self.root = (Path(d.name) / n for n in ("web", "to", "root"))
        for p in (self.web, self.root):
            p.mkdir()
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(self.web)))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        at = f"http://127.0.0.1:{server.server_port}"
        self.node_cpu, self.go_cpu, _ = outside.CPU[platform.machine()]
        for p in (mock.patch.object(outside, "NODE", at), mock.patch.object(outside, "GO", at), mock.patch.object(outside.shutil, "which", lambda _n: None)):
            p.start()
            self.addCleanup(p.stop)

    def put(self, name: str, data: bytes) -> str:
        file = self.web / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
        return hashlib.sha256(data).hexdigest()

    def nodes(self, sum_=""):
        self.put("index.json", json.dumps([{"version": "v25.1.0", "lts": False}, {"version": "v24.9.0", "lts": "Krypton"}, {"version": "v22.3.0", "lts": "Jod"}, {"version": "v22.2.0", "lts": False}]).encode())
        for v in ("v24.9.0", "v22.3.0"):
            name = f"node-{v}-linux-{self.node_cpu}.tar.gz"
            sha = self.put(f"{v}/{name}", packed(name[:-7], "node", f"#!/bin/sh\necho {v}\n"))
            self.put(f"{v}/SHASUMS256.txt", f"{sum_ or sha}  {name}\n".encode())

    def test_the_newest_node_of_the_version_that_is_asked_for(self):
        self.nodes()
        for text, version in (("22\n", "v22.3.0"), ('{"engines": {"node": ">=22"}}', "v22.3.0"), ("nodejs 22.1.0\npython 3.12\n", "v22.3.0"), ("lts/*", "v24.9.0"), ('{"name": "x"}', "v24.9.0")):
            (self.root / "asks").write_text(text)
            bin_ = outside.node(self.root, "asks", self.to)
            self.assertIn(version, (bin_ / "node").read_text(), text)
        (self.root / "asks").write_text("19")
        with self.assertRaisesRegex(providers.Failed, "no Node 19"):
            outside.node(self.root, "asks", self.to)

    def test_what_is_not_what_its_maker_says_is_not_unpacked(self):
        self.nodes(sum_="0" * 64)
        (self.root / "asks").write_text("22")
        with self.assertRaisesRegex(providers.Failed, "is not what its maker says"):
            outside.node(self.root, "asks", self.to)
        self.assertFalse(self.to.exists())

    def test_the_newest_go(self):
        data = packed("go", "go", "go")
        sha = self.put("go1.27.5.tar.gz", data)
        with mock.patch.object(outside, "fetched", side_effect=lambda url: json.dumps([{"files": [
                {"os": "darwin", "arch": self.go_cpu, "kind": "archive", "filename": "x", "sha256": "0"}, {"os": "linux", "arch": self.go_cpu, "kind": "archive", "filename": "go1.27.5.tar.gz", "sha256": sha}]}]).encode() if "mode=json" in url else data):
            self.assertTrue((outside.go(self.to) / "go").exists())

    def test_what_cannot_be_had_is_said_and_the_rest_comes(self):
        said = []
        bench = machine.Bench()
        with mock.patch.object(machine, "tell", lambda _s, doing="", **_k: said.append(doing)), mock.patch.object(providers.time, "sleep"), mock.patch("builtins.print"), \
                mock.patch.object(outside, "packages", side_effect=providers.Failed("no network")), mock.patch.object(outside, "docker"), mock.patch.dict(os.environ, {"PATH": "/usr/bin"}):
            self.nodes()
            (self.root / "asks").write_text("22")
            env = {"PATH": "/usr/bin"}
            outside.tools(self.root, {"node": "asks", "go": "", "tools": ""}, False, bench, env, self.to)
            self.assertTrue(env["PATH"].startswith(str(self.to)) and os.environ["PATH"].startswith(str(self.to)))
        self.assertEqual((said, bench.lacks), (["the system's packages", "Docker", "Node"], ["the system's packages: the system's packages: no network"]))


if __name__ == "__main__":
    unittest.main()
