"""The nightly supply: which images it keeps, and a machine started from last night's or prepared anew."""

import gzip
import hashlib
import io
import json
import os
import sys
import tarfile
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ci"))
import supply  # noqa: E402
from standards_ci import github, job, machines, report, shell  # noqa: E402
from tests.test_gateway import Upstream  # noqa: E402

STORE = "ghcr.io/o/standards-supply"


class Images(unittest.TestCase):
    def docker(self, digests, fails=()):
        self.made = []

        def run(*args, limit=0):
            if "inspect" in args:
                found = digests.get(args[-1], "")
                return SimpleNamespace(returncode=0 if found else 1, stdout=found + "\n", stderr="")
            self.made.append(args[-1])
            return SimpleNamespace(returncode=int(args[-1] in fails), stdout="", stderr="denied")
        for p in (mock.patch.object(supply, "docker", run), mock.patch.object(supply.time, "sleep")):
            p.start()
            self.addCleanup(p.stop)

    def test_only_what_is_new_or_has_changed_is_copied(self):
        self.docker({"docker.io/library/redis:8": "sha256:1", f"{STORE}:library-redis-8": "sha256:1",
                     "docker.io/library/postgres:16": "sha256:3", f"{STORE}:library-postgres-16": "sha256:2", "docker.io/library/busybox:1": "sha256:4",
                     f"{STORE}:library-gone-1": "sha256:5"})
        self.assertEqual(supply.keep_images({"library/redis:8", "library/postgres:16", "library/busybox:1", "library/gone:1"}, STORE), [])
        self.assertEqual(self.made, ["docker.io/library/busybox:1", "docker.io/library/postgres:16"])

    def test_one_that_cannot_be_copied_is_named_and_the_others_are_kept(self):
        self.docker({}, fails=["docker.io/library/a:1"])
        self.assertEqual(supply.keep_images({"library/a:1", "library/b:1"}, STORE), ["library/a:1"])
        self.assertEqual(self.made.count("docker.io/library/a:1"), supply.TRIES)

    def test_what_tests_ask_for_is_read_from_the_records(self):
        answers = {"user/repos": [{"full_name": "o/a", "default_branch": "main", "archived": False, "fork": False, "private": True}, {"full_name": "o/old", "default_branch": "main", "archived": True, "fork": False}],
                   "repos/o/a/actions/runs/5/artifacts": [{"id": 9, "expired": False}]}
        record = {"record.json": json.dumps({"jobs": [{"images": ["library/redis:8"]}, {}]}).encode()}
        with mock.patch.object(github, "every", lambda path, key=None, **q: answers[path]), \
             mock.patch.object(github, "get", lambda path, **q: {"workflow_runs": [{"id": 5}]}), mock.patch.object(github, "artifact", lambda repo, n: record):
            self.assertEqual(supply.asked(), {"library/redis:8"})


class Kept(unittest.TestCase):
    def store(self, made):
        up = Upstream(self)
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w") as t:
            entry = tarfile.TarInfo("machine")
            entry.size = 4
            t.addfile(entry, io.BytesIO(b"disk"))
        layer, about = gzip.compress(raw.getvalue()), json.dumps({"config": {"Labels": {machines.MADE: made}}}).encode()
        name = {b: "sha256:" + hashlib.sha256(b).hexdigest() for b in (layer, about)}
        manifest = json.dumps({"config": {"digest": name[about]}, "layers": [{"digest": name[layer]}]}).encode()
        up.table = {f"/v2/o/s/manifests/{machines.tag('fedora')}": (200, {}, manifest), f"/v2/o/s/blobs/{name[about]}": (200, {}, about), f"/v2/o/s/blobs/{name[layer]}": (200, {}, layer)}
        return f"{up.url}/o/s"

    def fetch(self, days):
        made = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with tempfile.TemporaryDirectory() as d:
            to = Path(d) / "x"
            return machines.fetch(self.store(made), machines.tag("fedora"), to), to.read_bytes() if to.exists() else b""

    def test_last_nights_is_used_and_an_old_one_is_not(self):
        self.assertEqual(self.fetch(0), (True, b"disk"))
        self.assertEqual(self.fetch(machines.FRESH), (False, b""))

    def host(self, store=""):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        did = []

        def sh(command, **kw):
            did.append(" ".join(command[2:]) if isinstance(command, list) else command)
            return shell.Done(0, "", 0.1)
        return machines.Host(SimpleNamespace(shell=sh, out=Path(d.name)), store), did

    def test_a_store_that_does_not_answer_means_a_machine_prepared_here(self):
        host, did = self.host(f"{Upstream(self).url}/o/s")
        host.machine("one", "fedora").make()
        self.assertTrue(any(x.startswith(f"init {machines.IMAGES['fedora']} ") for x in did))
        self.assertTrue(any("prepare.sh" in x for x in did))

    def test_a_kept_machine_gets_a_name_of_its_own_and_is_not_prepared(self):
        made = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        host, did = self.host(self.store(made))
        host.machine("one", "fedora").make()
        self.assertTrue(any(x.startswith("init standards-fedora ") for x in did))
        self.assertTrue(any("systemd-machine-id-setup" in x for x in did))
        self.assertFalse(any("prepare.sh" in x for x in did))

    def test_the_name_changes_with_what_prepares_it(self):
        self.assertRegex(machines.tag("rocky"), r"^machine-rocky-[0-9a-f]{12}$")
        self.assertNotEqual(machines.tag("rocky").split("-")[2], machines.tag("fedora").split("-")[2])


class Said(unittest.TestCase):
    def test_a_job_says_what_it_was_given(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "docker.json").write_text(json.dumps({"images": {"library/redis:8": "hub", "library/x:1": "nobody", "library/y:1": "store"}}))
            with mock.patch.dict(os.environ, {"STANDARDS_GATEWAY": d, "STANDARDS_RUNNER": "unit", "STANDARDS_CACHE": "hit"}):
                self.assertEqual(job._supplied(), {"runner": "unit", "cache_hits": 1, "cache_misses": 0, "images": ["library/redis:8", "library/y:1"], "gateway_misses": ["library/x:1", "library/y:1"]})

    def test_how_long_a_job_waited_and_when_it_answered(self):
        jobs = [{"id": "unit"}, {"id": "e2e-1", "runner": "e2e"}, {"id": "image", "runner": "image"}]
        gh = [{"name": "ci / unit", "created_at": "2026-12-01T10:00:00Z", "started_at": "2026-12-01T10:00:30Z", "completed_at": "2026-12-01T10:02:00Z"},
              {"name": "ci / e2e", "created_at": "2026-12-01T10:00:00Z", "started_at": "2026-12-01T10:00:05Z", "completed_at": "2026-12-01T10:03:00Z"},
              {"name": "ci / again (e2e)", "created_at": "2026-12-01T10:04:00Z", "started_at": "2026-12-01T10:04:10Z", "completed_at": "2026-12-01T10:06:00Z"},
              {"name": "ci / image", "created_at": "2026-12-01T10:00:00Z", "started_at": None, "completed_at": None}]
        report.times(jobs, gh, "2026-12-01T09:59:00Z")
        self.assertEqual([(j.get("queue_seconds"), j.get("ended_seconds")) for j in jobs], [(30, 180), (10, 420), (None, None)])


if __name__ == "__main__":
    unittest.main()
